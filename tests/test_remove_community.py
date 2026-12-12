"""remove_community.py: takes the sample community out and nothing else."""
import pytest

from app.extensions import db
from app.models import Movie, MovieStats, Rating, Review, ReviewVote, User
from app.services.stats_service import update_movie_score
from remove_community import DOMAIN, count_community, remove


def sample(n):
    u = User(username=f"s{n}", email=f"s{n}@{DOMAIN}", password_hash="!sample-account", is_sample=True, email_verified=True)
    db.session.add(u)
    db.session.flush()
    return u


@pytest.fixture()
def world(app, make_user):
    db.session.add(Movie(tmdb_id=1, title="One", year=2000, genres=["Drama"]))
    db.session.add(Movie(tmdb_id=2, title="Two", year=2001, genres=["Drama"]))
    db.session.commit()
    real = make_user(username="real", email="real@example.com")
    demo = make_user(username="demo_user", email="demo_user@example.com")
    old_sample = make_user(username="old", email="old@framerate.local", is_sample=True)  # seed_data.py's users
    fakes = [sample(i) for i in range(5)]
    db.session.commit()
    # real ratings 5 on movie 1; the sample users all give 1, which drags the score down
    for u in (real, demo, old_sample):
        db.session.add(Rating(user_id=u.id, tmdb_id=1, score=5))
    for u in fakes:
        db.session.add(Rating(user_id=u.id, tmdb_id=1, score=1))
        db.session.add(Rating(user_id=u.id, tmdb_id=2, score=1))
    db.session.commit()
    rating = Rating.query.filter_by(user_id=fakes[0].id, tmdb_id=1).one()
    review = Review(rating_id=rating.id, body="sample review text")
    db.session.add(review)
    db.session.commit()
    db.session.add(ReviewVote(review_id=review.id, user_id=real.id, is_helpful=True))
    db.session.commit()
    for mid in (1, 2):
        update_movie_score(mid)
    return {"real": real, "demo": demo, "old": old_sample, "fakes": fakes}


def test_counts_before_removing(world):
    found = count_community()
    assert found["users"] == 5 and found["ratings"] == 10 and found["movies"] == 2


def test_removes_only_the_sample_community(world):
    before = db.session.get(MovieStats, 1).bayesian_rating
    remove(lambda *_: None)
    names = {u.username for u in User.query.all()}
    assert names == {"real", "demo_user", "old"}  # real, demo and the older seed_data user all survive
    assert Rating.query.count() == 3 and Review.query.count() == 0 and ReviewVote.query.count() == 0
    assert count_community()["users"] == 0
    assert db.session.get(MovieStats, 1).bayesian_rating > before  # the 1-star ratings no longer drag it down


def test_movie_with_only_sample_ratings_goes_back_to_zero_votes(world):
    remove(lambda *_: None)
    stats = db.session.get(MovieStats, 2)
    assert stats.total_votes == 0


def test_a_real_user_with_a_sample_looking_email_is_safe(world, make_user):
    imposter = make_user(username="imposter", email=f"imposter@{DOMAIN}")  # not is_sample
    remove(lambda *_: None)
    assert User.query.filter_by(username="imposter").count() == 1


def test_running_twice_is_harmless(world):
    remove(lambda *_: None)
    again = remove(lambda *_: None)
    assert again["users"] == 0
