"""Genre preferences nudge For You: they settle ties and close calls, they never change the shown score."""
import pytest

from app.extensions import db
from app.models import Movie, Rating, User
from app.models.preferences import UserPreferences
from app.services.recommendations import GENRE_BOOST_MAX, get_recommendations


@pytest.fixture()
def graph(app, make_user):
    """Two candidates (a Drama and a Horror) that the crowd rated exactly alike, so the model scores them equally."""
    db.session.add_all(
        [Movie(tmdb_id=i, title=f"Seen {i}", year=2000, genres=["Action"]) for i in (1, 2, 3)]
        + [
            Movie(tmdb_id=10, title="The Drama", year=2001, genres=["Drama"]),
            Movie(tmdb_id=11, title="The Horror", year=2002, genres=["Horror"]),
        ]
    )
    db.session.commit()
    me = make_user(username="me", email="me@example.com")
    crowd = [make_user(username=f"c{i}", email=f"c{i}@example.com") for i in range(6)]
    for u in [me] + crowd:
        for mid, score in ((1, 5), (2, 4), (3, 2)):
            db.session.add(Rating(user_id=u.id, tmdb_id=mid, score=score))
    for u in crowd:
        for mid in (10, 11):
            db.session.add(Rating(user_id=u.id, tmdb_id=mid, score=5))
    db.session.commit()
    return me


def set_genres(user, genres):
    prefs = UserPreferences.query.filter_by(user_id=user.id).first() or UserPreferences(user_id=user.id)
    prefs.genres = genres
    db.session.add(prefs)
    db.session.commit()


def titles(user):
    return [r["title"] for r in get_recommendations(user.id, 5) if r["reason"] == "collaborative"]


def test_the_two_candidates_really_are_tied_without_genres(graph):
    items = {r["title"]: r["predicted_score"] for r in get_recommendations(graph.id, 5)}
    assert items["The Drama"] == items["The Horror"]


def test_changing_favourite_genres_changes_the_order(graph):
    set_genres(graph, ["Drama"])
    assert titles(graph)[:2] == ["The Drama", "The Horror"]
    set_genres(graph, ["Horror"])
    assert titles(graph)[:2] == ["The Horror", "The Drama"]


def test_genre_match_is_not_case_sensitive(graph):
    set_genres(graph, ["horror"])
    assert titles(graph)[0] == "The Horror"


def test_the_shown_score_and_matches_are_reported(graph):
    plain = {r["title"]: r["predicted_score"] for r in get_recommendations(graph.id, 5)}
    set_genres(graph, ["Drama"])
    boosted = {r["title"]: r for r in get_recommendations(graph.id, 5)}
    assert boosted["The Drama"]["predicted_score"] == plain["The Drama"]  # the nudge is not added to the score
    assert boosted["The Drama"]["matched_genres"] == ["Drama"]
    assert boosted["The Horror"]["matched_genres"] == []


def test_a_nudge_cannot_beat_a_clearly_better_prediction(graph, make_user):
    # a third candidate that the crowd disliked (low prediction) stays below, even for a fan of its genre
    db.session.add(Movie(tmdb_id=12, title="The Comedy", year=2003, genres=["Comedy"]))
    db.session.commit()
    for u in User.query.filter(User.username.like("c%")):
        db.session.add(Rating(user_id=u.id, tmdb_id=12, score=1))
    db.session.commit()
    set_genres(graph, ["Comedy"])
    order = titles(graph)
    assert GENRE_BOOST_MAX < 1.0
    assert order.index("The Comedy") > order.index("The Drama")


def test_users_without_preferences_still_get_recommendations(graph):
    assert len(get_recommendations(graph.id, 5)) >= 2
