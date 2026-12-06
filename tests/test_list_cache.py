from app.services import tmdb


def fake_lists(monkeypatch):
    calls = []

    def fake_get(path, params=None):
        calls.append((path, params))
        return {"page": 1, "total_pages": 1, "total_results": 0, "results": []}

    monkeypatch.setattr(tmdb, "_get", fake_get)
    return calls


def test_popular_is_asked_from_tmdb_once(client, monkeypatch):
    calls = fake_lists(monkeypatch)
    for _ in range(3):
        assert client.get("/api/movies/popular").status_code == 200
    assert len(calls) == 1

    client.get("/api/movies/popular?page=2")  # another page is another request
    assert len(calls) == 2


def test_search_is_cached_per_query(client, monkeypatch):
    calls = fake_lists(monkeypatch)
    client.get("/api/movies/search?q=inception")
    client.get("/api/movies/search?q=inception")
    client.get("/api/movies/search?q=matrix")
    assert len(calls) == 2


def test_the_cache_expires(app, client, monkeypatch):
    calls = fake_lists(monkeypatch)
    app.config["LIST_CACHE_MINUTES"] = 0  # every cached answer counts as old
    client.get("/api/movies/popular")
    client.get("/api/movies/popular")
    assert len(calls) == 2