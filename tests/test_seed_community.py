"""seed_community.py: the fake community has to behave like a real one, or testing against it means nothing."""
import pytest
from sqlalchemy import func

from app.extensions import db
from app.models import Favorite, Movie, MovieStats, Rating, Review, ReviewVote, SuspicionCase, User, WatchlistItem
from app.services.suspicion_service import run_detection
from app.services.wilson import wilson_lower_bound
from seed_community import DOMAIN, build

GENRES = ["Action", "Drama", "Comedy", "Horror", "Sci-Fi", "Romance"]


@pytest.fixture()
def catalog(app):
    for i in range(30):
        db.session.add(Movie(tmdb_id=5000 + i, title=f"Catalog Movie {i}", year=2000 + i, genres=[GENRES[i % 6], GENRES[(i + 2) % 6]]))
    db.session.commit()


def seed(users=80, seed_value=1):
    return build(users, 25, seed_value, lambda *_: None)


def community():
    return User.query.filter(User.email.like(f"%@{DOMAIN}"))


def test_it_creates_a_community_with_every_kind_of_activity(catalog):
    info = seed()
    assert community().count() == 80
    assert Rating.query.count() == info["ratings"] > 500
    assert Review.query.count() == info["reviews"] > 50
    assert ReviewVote.query.count() == info["votes"] > 200
    assert WatchlistItem.query.count() > 0 and Favorite.query.count() > 0
    assert info["people"][0]["fav"]  # everyone has tastes


def test_accounts_are_marked_as_samples_and_cannot_log_in(catalog, client):
    seed(30)
    assert all(u.is_sample and u.email_verified for u in community())
    sample = community().first()
    assert client.post("/api/auth/login", json={"identifier": sample.username, "password": "anything"}).status_code == 401


def test_there_is_a_mix_of_account_ages(catalog):
    seed(200)
    days = sorted((db.session.query(func.now()).scalar().replace(tzinfo=None) - u.created_at.replace(tzinfo=None)).days for u in community())
    assert days[0] < 7 and days[-1] > 100  # brand-new accounts and long-time members


def test_ratings_votes_and_reviews_are_consistent(catalog):
    seed()
    # one rating per user per movie, scores 1 to 5, a review belongs to one rating
    assert db.session.query(Rating.user_id, Rating.tmdb_id).distinct().count() == Rating.query.count()
    assert db.session.query(func.min(Rating.score), func.max(Rating.score)).one() == (1, 5)
    # nobody votes on their own review, and votes only come from people who saw the movie
    own = (
        db.session.query(ReviewVote)
        .join(Review, Review.id == ReviewVote.review_id)
        .join(Rating, Rating.id == Review.rating_id)
        .filter(Rating.user_id == ReviewVote.user_id)
        .count()
    )
    assert own == 0
    voters_without_rating = (
        db.session.query(ReviewVote)
        .join(Review, Review.id == ReviewVote.review_id)
        .join(Rating, Rating.id == Review.rating_id)
        .outerjoin(
            Rating.__table__.alias("voter_rating"),
            (db.text("voter_rating.user_id = review_votes.user_id")) & (db.text("voter_rating.tmdb_id = ratings.tmdb_id")),
        )
        .filter(db.text("voter_rating.id IS NULL"))
        .count()
    )
    assert voters_without_rating == 0


def test_a_long_tail_and_the_bayesian_score_pulls_obscure_movies_down(app):
    # a realistic catalog: with only 25 movies nobody would be obscure
    for i in range(150):
        db.session.add(Movie(tmdb_id=7000 + i, title=f"Big Catalog {i}", year=1990 + i % 30, genres=[GENRES[i % 6], GENRES[(i + 2) % 6]]))
    db.session.commit()
    info = build(300, 150, 1, lambda *_: None)
    counts = sorted(db.session.query(MovieStats.total_votes).all(), reverse=True)
    assert counts[0][0] > 10 * max(1, counts[-1][0])  # a few movies get most of the ratings
    gem = db.session.get(MovieStats, info["gems"][0])
    assert gem.total_votes < 40 and gem.average_rating > gem.bayesian_rating  # few ratings: pulled toward the middle
    popular = db.session.get(MovieStats, info["crowd"][0])
    assert popular.total_votes > gem.total_votes * 3
    assert abs(popular.average_rating - popular.bayesian_rating) < abs(gem.average_rating - gem.bayesian_rating)


def test_the_wilson_ranking_prefers_90_of_100_over_3_of_3(catalog):
    info = seed(300)
    movie_id, big, small = info["showcase"]

    def votes(review_id):
        rows = db.session.query(ReviewVote.is_helpful).filter_by(review_id=review_id).all()
        return sum(1 for (h,) in rows if h), len(rows)

    (bh, bn), (sh, sn) = votes(big), votes(small)
    assert (sh, sn) == (3, 3) and bn >= 90 and bh / bn == pytest.approx(0.9, abs=0.02)
    assert wilson_lower_bound(bh, bn) > wilson_lower_bound(sh, sn)


def test_the_reviews_endpoint_ranks_by_helpfulness(catalog, client):
    info = seed(300)
    movie_id, big, small = info["showcase"]
    body = client.get(f"/api/movies/{movie_id}/reviews").get_json()
    ids = [r["id"] for r in body if r["id"] is not None]
    assert ids.index(big) < ids.index(small)


def test_running_it_again_replaces_the_community_and_leaves_real_users_alone(catalog):
    real = User(username="real_person", email="real@example.com", password_hash="x")
    db.session.add(real)
    db.session.commit()
    seed(60, seed_value=1)
    first = {u.username for u in community()}
    seed(60, seed_value=2)
    assert community().count() == 60 and {u.username for u in community()} != first
    assert db.session.get(User, real.id) is not None
    # every movie's stats match the ratings that exist now (nothing left over from the first run)
    for stats in MovieStats.query:
        active = Rating.query.filter_by(tmdb_id=stats.movie_id, status="active").count()
        assert stats.total_votes == active


def test_same_seed_same_community(catalog):
    seed(50, seed_value=7)
    first = (Rating.query.count(), Review.query.count(), ReviewVote.query.count())
    seed(50, seed_value=7)
    assert (Rating.query.count(), Review.query.count(), ReviewVote.query.count()) == first


def test_a_genuine_looking_community_does_not_trip_the_fake_rating_detector(catalog):
    seed(300)
    assert run_detection() == []
    assert SuspicionCase.query.count() == 0


def test_the_older_seed_script_no_longer_wipes_this_community(catalog):
    from seed_data import seed_movies, seed_users

    seed(40)
    seed_movies()
    seed_users(5)
    assert community().count() == 40
    assert User.query.filter(User.email.like("%@framerate.local")).count() == 5


def test_too_few_movies_stops_with_a_clear_message(app):
    for i in range(5):
        db.session.add(Movie(tmdb_id=9000 + i, title=f"Only {i}", genres=["Drama"]))
    db.session.commit()
    with pytest.raises(SystemExit) as stop:
        build(30, 5, 1, lambda *_: None)
    assert "Only 5 movies" in str(stop.value)
