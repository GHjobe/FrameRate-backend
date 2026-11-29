import pytest

from app.extensions import db
from app.models.movie_stats import MovieStats
from app.services import discovery, tmdb

RESULT = {
    "id": 27205, "title": "Inception", "release_date": "2010-07-15",
    "overview": "A thief who steals secrets through dreams.",
    "poster_path": "/p.jpg", "backdrop_path": "/b.jpg", "genre_ids": [28, 878],
}
WATCH = {
    "id": 27205,
    "results": {
        "PH": {
            "link": "https://www.themoviedb.org/movie/27205/watch?locale=PH",
            "flatrate": [{"provider_id": 8, "provider_name": "Netflix", "logo_path": "/n.jpg", "display_priority": 1}],
            "rent": [{"provider_id": 2, "provider_name": "Apple TV", "logo_path": "/a.jpg", "display_priority": 1}],
            "buy": [{"provider_id": 3, "provider_name": "Google Play", "logo_path": "/g.jpg", "display_priority": 1}],
            "ads": [{"provider_id": 300, "provider_name": "Pluto TV", "logo_path": "/p.jpg", "display_priority": 2}],
            "free": [{"provider_id": 538, "provider_name": "Plex", "logo_path": "/x.jpg", "display_priority": 1}],
        }
    },
}


@pytest.fixture(autouse=True)
def clean_watch_cache():
    discovery.clear_watch_cache()
    yield
    discovery.clear_watch_cache()


@pytest.fixture()
def fake_tmdb(monkeypatch):
    """Replaces the one function that talks to TMDB, so tests never use the network."""
    calls = []

    def fake_get(path, params=None):
        calls.append((path, params))
        if path in ("/discover/movie", "/movie/popular"):
            return {"page": 1, "total_pages": 3, "total_results": 55, "results": [RESULT]}
        if path == "/movie/27205/watch/providers":
            return WATCH
        if path == "/movie/1/watch/providers":
            return {"id": 1, "results": {}}
        raise tmdb.TMDBError("MOVIE_NOT_FOUND", "Movie not found.", 404)

    monkeypatch.setattr(tmdb, "_get", fake_get)
    return calls


def tmdb_down(monkeypatch):
    def down(path, params=None):
        raise tmdb.TMDBError("TMDB_UNAVAILABLE", "down", 503)

    monkeypatch.setattr(tmdb, "_get", down)


# ---- discover and popular ---------------------------------------------------------

def test_discover_sends_the_filters_to_tmdb(client, fake_tmdb):
    response = client.get("/api/movies/discover?genre=Sci-Fi&year=2010&min_rating=4&sort=top_rated")
    assert response.status_code == 200
    body = response.get_json()
    assert body["results"][0]["id"] == 27205
    assert body["results"][0]["genres"] == ["Action", "Sci-Fi"]
    assert body["totalPages"] == 3

    path, params = fake_tmdb[0]
    assert path == "/discover/movie"
    assert params["with_genres"] == 878
    assert params["primary_release_year"] == 2010
    assert params["vote_average.gte"] == 8.0  # 4 stars is 8 on TMDB's 10-point scale
    assert params["sort_by"] == "vote_average.desc"
    assert params["vote_count.gte"] == 200


def test_discover_defaults_to_popularity(client, fake_tmdb):
    assert client.get("/api/movies/discover").status_code == 200
    params = fake_tmdb[0][1]
    assert params["sort_by"] == "popularity.desc"
    assert "with_genres" not in params


def test_newest_does_not_include_unreleased_movies(client, fake_tmdb):
    client.get("/api/movies/discover?sort=newest")
    assert "primary_release_date.lte" in fake_tmdb[0][1]


def test_results_carry_the_frameratee_score_and_rating_count(client, make_movie, fake_tmdb):
    make_movie(tmdb_id=27205, title="Inception")
    db.session.add(MovieStats(movie_id=27205, total_votes=12, average_rating=4.2, bayesian_rating=4.0))
    db.session.commit()
    result = client.get("/api/movies/discover").get_json()["results"][0]
    assert result["score"] == 4.0
    assert result["ratings"] == 12


@pytest.mark.parametrize(
    "name,value",
    [
        ("genre", "nope"),
        ("year", "abc"),
        ("year", "1500"),
        ("min_rating", "9"),
        ("min_rating", "abc"),
        ("sort", "best"),
        ("page", "0"),
    ],
)
def test_discover_rejects_bad_input(client, fake_tmdb, name, value):
    response = client.get(f"/api/movies/discover?{name}={value}")
    assert response.status_code == 400
    error = response.get_json()["error"]
    assert error["code"] == "VALIDATION"
    assert name in error["fields"]
    assert fake_tmdb == []  # TMDB was never called


def test_popular_returns_a_page(client, fake_tmdb):
    response = client.get("/api/movies/popular?page=2")
    assert response.status_code == 200
    assert response.get_json()["results"][0]["id"] == 27205
    assert fake_tmdb[0] == ("/movie/popular", {"page": 2})


def test_discover_when_tmdb_is_down_is_a_clear_503(client, monkeypatch):
    tmdb_down(monkeypatch)
    response = client.get("/api/movies/discover")
    assert response.status_code == 503
    assert response.get_json()["error"]["code"] == "TMDB_UNAVAILABLE"


# ---- genres -----------------------------------------------------------------------

def test_genres_are_listed_by_name(client):
    genres = client.get("/api/genres").get_json()["genres"]
    names = [g["name"] for g in genres]
    assert names == sorted(names)
    assert {"id": 878, "name": "Sci-Fi"} in genres
    assert {"id": 28, "name": "Action"} in genres


# ---- streaming availability -------------------------------------------------------

def test_watch_providers_are_grouped_with_the_credit(client, fake_tmdb):
    response = client.get("/api/movies/27205/watch")
    assert response.status_code == 200
    body = response.get_json()
    assert body["region"] == "PH"
    assert [p["name"] for p in body["stream"]] == ["Netflix"]
    assert [p["name"] for p in body["rent"]] == ["Apple TV"]
    assert [p["name"] for p in body["buy"]] == ["Google Play"]
    assert [p["name"] for p in body["other"]] == ["Plex", "Pluto TV"]
    assert body["stream"][0]["logo"] == "https://image.tmdb.org/t/p/w92/n.jpg"
    assert "JustWatch" in body["credit"]
    assert body["link"].startswith("https://www.themoviedb.org/")


def test_watch_providers_are_cached(client, fake_tmdb):
    client.get("/api/movies/27205/watch")
    client.get("/api/movies/27205/watch")
    assert [path for path, _ in fake_tmdb] == ["/movie/27205/watch/providers"]


def test_watch_with_nothing_found_returns_empty_lists(client, fake_tmdb):
    response = client.get("/api/movies/1/watch")
    assert response.status_code == 200
    body = response.get_json()
    assert body["stream"] == body["rent"] == body["buy"] == body["other"] == []
    assert body["link"] is None


def test_watch_region_is_checked_and_uppercased(client, fake_tmdb):
    assert client.get("/api/movies/27205/watch?region=PHL").status_code == 400
    response = client.get("/api/movies/27205/watch?region=us")
    assert response.status_code == 200
    assert response.get_json()["region"] == "US"


def test_watch_serves_the_old_copy_when_tmdb_is_down(app, client, fake_tmdb, monkeypatch):
    app.config["WATCH_CACHE_HOURS"] = 0  # every cached copy counts as old
    first = client.get("/api/movies/27205/watch").get_json()
    tmdb_down(monkeypatch)
    response = client.get("/api/movies/27205/watch")
    assert response.status_code == 200
    assert response.get_json() == first


def test_watch_for_an_unknown_movie_is_a_404(client, fake_tmdb):
    response = client.get("/api/movies/999/watch")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "MOVIE_NOT_FOUND"