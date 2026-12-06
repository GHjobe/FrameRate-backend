"""Browse, discovery and streaming availability (API-06).

Every call to TMDB goes through app.services.tmdb._get, so tests can replace that one function."""
import time
from datetime import datetime, timezone

from flask import current_app

from app.extensions import db
from app.services import tmdb
from app.services.tmdb import GENRES, TMDBError, movie_to_public

# sort name -> TMDB settings. TMDB's own "top rated" ranks movies with a handful of votes first,
# so top_rated and newest also ask for a minimum number of votes.
SORTS = {
    "popularity": {"sort_by": "popularity.desc"},
    "top_rated": {"sort_by": "vote_average.desc", "vote_count.gte": 200},
    "most_rated": {"sort_by": "vote_count.desc"},
    "newest": {"sort_by": "primary_release_date.desc", "vote_count.gte": 10},
}

GENRE_IDS_BY_NAME = {name.lower(): genre_id for genre_id, name in GENRES.items()}

JUSTWATCH_CREDIT = "Streaming availability data provided by JustWatch."

_watch_cache = {}  # (tmdb_id, region) -> (time saved, result). Kept in memory, cleared on restart.


def clear_watch_cache():
    _watch_cache.clear()


# ---- genres -----------------------------------------------------------------------

def list_genres():
    return sorted(({"id": i, "name": name} for i, name in GENRES.items()), key=lambda g: g["name"])


def genre_id(value):
    """Accept a TMDB genre id ("878") or a name ("Sci-Fi"). Returns the id, or None if unknown."""
    value = value.strip()
    if value.isdigit() and int(value) in GENRES:
        return int(value)
    return GENRE_IDS_BY_NAME.get(value.lower())


# ---- discover and popular ---------------------------------------------------------

def _movies_page(data, page):
    """Save a page of TMDB results in the movies table and return it in the frontend's shape.
    Each movie carries FrameRate's own score and rating count (movie_to_public reads movie_stats)."""
    movies = [tmdb._save(item, detailed=False) for item in data.get("results", []) if item.get("id")]
    db.session.commit()
    return {
        "results": [movie_to_public(m) for m in movies],
        "page": data.get("page", page),
        "totalPages": min(data.get("total_pages", 1), 500),
        "totalResults": data.get("total_results", len(movies)),
        "cached": False,
    }


def discover_movies(genre=None, year=None, min_rating=None, sort="popularity", page=1):
    """genre is a TMDB genre id. min_rating is on the 5-star scale and doubled for TMDB's 10 points."""
    params = {"include_adult": "false", "page": page, **SORTS[sort]}
    if sort == "newest":
        params["primary_release_date.lte"] = datetime.now(timezone.utc).date().isoformat()  # no unreleased films
    if genre is not None:
        params["with_genres"] = genre
    if year is not None:
        params["primary_release_year"] = year
    if min_rating is not None:
        params["vote_average.gte"] = round(min_rating * 2, 1)
    return _movies_page(tmdb.get_list("/discover/movie", params), page)


def popular_movies(page=1):
    return _movies_page(tmdb.get_list("/movie/popular", {"page": page}), page)

def similar_movies(tmdb_id, page=1):
    return _movies_page(tmdb.get_list(f"/movie/{tmdb_id}/similar", {"page": page}), page)


# ---- streaming availability -------------------------------------------------------

def _providers(items):
    base = current_app.config["TMDB_IMAGE_BASE"]
    seen, result = set(), []
    for item in sorted(items, key=lambda p: p.get("display_priority", 999)):
        if item.get("provider_id") in seen:
            continue
        seen.add(item.get("provider_id"))
        logo = item.get("logo_path")
        result.append({
            "id": item.get("provider_id"),
            "name": item.get("provider_name", ""),
            "logo": f"{base}/w92{logo}" if logo else "",
        })
    return result


def _group(region, data):
    entry = (data.get("results") or {}).get(region) or {}
    return {
        "region": region,
        "link": entry.get("link"),
        "stream": _providers(entry.get("flatrate", [])),
        "rent": _providers(entry.get("rent", [])),
        "buy": _providers(entry.get("buy", [])),
        "other": _providers(entry.get("ads", []) + entry.get("free", [])),
        "credit": JUSTWATCH_CREDIT,
    }


def get_watch_providers(tmdb_id, region):
    """Where a movie can be watched in a region, grouped as stream, rent, buy and other.
    Cached for WATCH_CACHE_HOURS. If TMDB is down, an older cached copy is served."""
    key = (tmdb_id, region)
    ttl = current_app.config["WATCH_CACHE_HOURS"] * 3600
    cached = _watch_cache.get(key)
    if cached and time.monotonic() - cached[0] < ttl:
        return cached[1]
    try:
        data = tmdb._get(f"/movie/{tmdb_id}/watch/providers")
    except TMDBError as error:
        if cached and error.code != "MOVIE_NOT_FOUND":
            return cached[1]
        raise
    result = _group(region, data)
    _watch_cache[key] = (time.monotonic(), result)
    return result