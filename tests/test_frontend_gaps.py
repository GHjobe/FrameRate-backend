import pytest

from app.extensions import db
from app.models import Rating, User, WatchlistItem
from app.models.movie_stats import MovieStats
from app.services import tmdb

RESULT = {
    "id": 603, "title": "The Matrix", "release_date": "1999-03-31",
    "overview": "A hacker learns the truth.", "poster_path": "/m.jpg", "backdrop_path": "/mb.jpg",
    "genre_ids": [28, 878],
}


@pytest.fixture()
def fake_tmdb(monkeypatch):
    """Replaces the one function that talks to TMDB, so tests never use the network."""
    def fake_get(path, params=None):
        if path == "/movie/27205/similar":
            return {"page": 1, "total_pages": 2, "total_results": 30, "results": [RESULT]}
        raise tmdb.TMDBError("MOVIE_NOT_FOUND", "Movie not found.", 404)

    monkeypatch.setattr(tmdb, "_get", fake_get)


@pytest.fixture()
def signed_in(client):
    response = client.post(
        "/api/auth/register",
        json={"username": "demo", "email": "demo@example.com", "password": "Passw0rd123"},
    )
    assert response.status_code == 201
    User.query.update({"email_verified": True})  # unverified users cannot rate (SEC-06)
    db.session.commit()
    return client


def test_similar_movies_are_a_movie_page(client, fake_tmdb):
    response = client.get("/api/movies/27205/similar")
    assert response.status_code == 200
    body = response.get_json()
    assert body["results"][0]["id"] == 603
    assert body["results"][0]["genres"] == ["Action", "Sci-Fi"]
    assert body["totalPages"] == 2


def test_similar_movies_reject_a_bad_page_and_unknown_movie(client, fake_tmdb):
    assert client.get("/api/movies/27205/similar?page=0").status_code == 400
    response = client.get("/api/movies/999/similar")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "MOVIE_NOT_FOUND"


def test_details_include_the_star_distribution(client, make_user, make_movie):
    make_movie(tmdb_id=27205, title="Inception", runtime=148)
    for score, status in [(5, "active"), (5, "active"), (3, "active"), (1, "quarantined")]:
        user = make_user()
        db.session.add(Rating(user_id=user.id, tmdb_id=27205, score=score, status=status))
    db.session.commit()

    body = client.get("/api/movies/27205").get_json()
    assert body["distribution"] == {"1": 0, "2": 0, "3": 1, "4": 0, "5": 2}  # the quarantined 1 is not counted


def test_top_rated_returns_full_movies_that_have_ratings(client, make_movie):
    make_movie(tmdb_id=27205, title="Inception", year=2010, genres=["Sci-Fi"], poster_path="/p.jpg")
    make_movie(tmdb_id=603, title="Unrated")
    db.session.add(MovieStats(movie_id=27205, total_votes=12, average_rating=4.2, bayesian_rating=4.0))
    db.session.commit()

    movies = client.get("/api/movies/top-rated").get_json()
    assert [m["id"] for m in movies] == [27205]  # the unrated movie is left out
    assert movies[0]["title"] == "Inception"
    assert movies[0]["poster"] == "https://image.tmdb.org/t/p/w500/p.jpg"
    assert movies[0]["score"] == 4.0
    assert movies[0]["ratings"] == 12


def test_watchlist_items_carry_the_movie(signed_in, make_movie):
    make_movie(tmdb_id=27205, title="Inception", year=2010, runtime=148)
    user_id = signed_in.get("/api/auth/me").get_json()["id"]
    db.session.add(WatchlistItem(user_id=user_id, tmdb_id=27205, status="on_hold"))
    db.session.commit()

    body = signed_in.get("/api/watchlist").get_json()
    assert body["counts"]["on_hold"] == 1
    movie = body["items"][0]["movie"]
    assert movie["title"] == "Inception"
    assert movie["year"] == 2010
    assert movie["runtime"] == 148


def test_unknown_movies_are_a_404_in_ratings_and_watchlist(signed_in, fake_tmdb):
    for response in (
        signed_in.put("/api/movies/999/rating", json={"score": 4}),
        signed_in.put("/api/watchlist/999", json={"status": "plan"}),
    ):
        assert response.status_code == 404
        assert response.get_json()["error"]["code"] == "MOVIE_NOT_FOUND"


def test_validation_errors_use_the_code_validation(signed_in, fake_tmdb):
    for response in (
        signed_in.put("/api/movies/27205/rating", json={"score": 9}),
        signed_in.put("/api/watchlist/27205", json={"status": "someday"}),
        signed_in.get("/api/watchlist?status=someday"),
    ):
        assert response.status_code == 400
        assert response.get_json()["error"]["code"] == "VALIDATION"

def test_top_rated_pages_through_the_ranking_without_repeats(client, make_movie):
    for i in range(7):
        make_movie(tmdb_id=9000 + i, title=f"Ranked {i}")
        db.session.add(MovieStats(movie_id=9000 + i, total_votes=5, average_rating=4.0, bayesian_rating=3.0 + i / 10))
    db.session.commit()

    first = client.get("/api/movies/top-rated?per_page=3").get_json()
    second = client.get("/api/movies/top-rated?per_page=3&page=2").get_json()
    third = client.get("/api/movies/top-rated?per_page=3&page=3").get_json()
    ids = [m["id"] for m in first + second + third]
    assert ids == [9006, 9005, 9004, 9003, 9002, 9001, 9000]  # best first, each movie once
    assert len(third) == 1  # a short page tells the frontend there is no more
    assert client.get("/api/movies/top-rated?page=9").get_json() == []


def test_top_rated_rejects_bad_paging(client):
    for query in ("page=0", "page=abc", "per_page=0", "per_page=61", "per_page=x"):
        assert client.get(f"/api/movies/top-rated?{query}").status_code == 400, query
