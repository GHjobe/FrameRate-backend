import pytest

from app.extensions import db
from app.models import User
from app.models.movie_stats import MovieStats
from app.services import tmdb

INCEPTION = {
    "id": 27205, "title": "Inception", "release_date": "2010-07-15", "runtime": 148,
    "overview": "A thief who steals secrets through dreams.",
    "poster_path": "/p.jpg", "backdrop_path": "/b.jpg",
    "genres": [{"id": 878, "name": "Science Fiction"}, {"id": 28, "name": "Action"}],
}


@pytest.fixture()
def fake_tmdb(monkeypatch):
    """Replaces the one function that talks to TMDB, so the test never uses the network."""
    def fake_get(path, params=None):
        if path == "/movie/27205":
            return INCEPTION
        raise tmdb.TMDBError("MOVIE_NOT_FOUND", "Movie not found.", 404)

    monkeypatch.setattr(tmdb, "_get", fake_get)


def stats_for(tmdb_id):
    db.session.expire_all()
    return db.session.get(MovieStats, tmdb_id)


def test_rating_a_movie_updates_its_stats(client, fake_tmdb):
    response = client.post(
        "/api/auth/register",
        json={"username": "rater", "email": "rater@example.com", "password": "Passw0rd123"},
    )
    assert response.status_code == 201
    User.query.update({"email_verified": True})  # unverified users cannot rate (SEC-06)
    db.session.commit()

    assert client.put("/api/movies/27205/rating", json={"score": 5}).status_code == 201
    stats = stats_for(27205)
    assert stats.total_votes == 1
    assert stats.average_rating == 5.0
    assert stats.bayesian_rating == 3.73

    assert client.put("/api/movies/27205/rating", json={"score": 3}).status_code == 200
    assert stats_for(27205).average_rating == 3.0

    assert client.delete("/api/movies/27205/rating").status_code == 200
    assert stats_for(27205).total_votes == 0


def test_unknown_url_is_a_json_404(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "NOT_FOUND"


def test_wrong_method_is_a_json_405(client):
    response = client.post("/api/health")
    assert response.status_code == 405
    assert response.get_json()["error"]["code"] == "METHOD_NOT_ALLOWED"