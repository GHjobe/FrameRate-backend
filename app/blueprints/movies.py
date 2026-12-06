"""Movie search, details, discovery and streaming availability (TMDB wrapper).
Owner: Dev 3 (API-03, API-06, API-07)."""
import re
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request

from app.api_errors import api_error
from app.services.discovery import (
    SORTS,
    discover_movies,
    genre_id,
    get_watch_providers,
    popular_movies,
    similar_movies,
)
from app.services.stats_service import rating_distribution
from app.services.tmdb import TMDBError, get_or_fetch_movie, movie_to_public, search_movies

bp = Blueprint("movies", __name__, url_prefix="/api/movies")

DEFAULT_REGION = "PH"  # same default as user_preferences.region


def _read_page():
    """The ?page= value as a number from 1 to 500, or None when it is not valid."""
    try:
        page = int(request.args.get("page", 1))
    except ValueError:
        return None
    return page if 1 <= page <= 500 else None


def _bad_page():
    return api_error("VALIDATION", "Invalid page number.", 400, {"page": "Use a number from 1 to 500."})


def _tmdb_error(error):
    return api_error(error.code, error.message, error.status)


@bp.get("/search")
def search_route():
    query = request.args.get("q", "").strip()
    if len(query) > 100:
        return api_error("VALIDATION", "Search term is too long.", 400, {"q": "Use 100 characters or fewer."})
    page = _read_page()
    if page is None:
        return _bad_page()
    if not query:
        return jsonify(results=[], page=1, totalPages=0, totalResults=0, cached=False)
    try:
        return jsonify(search_movies(query, page))
    except TMDBError as error:
        return _tmdb_error(error)


@bp.get("/discover")
def discover_route():
    page = _read_page()
    if page is None:
        return _bad_page()

    fields = {}

    genre = None
    raw_genre = request.args.get("genre", "").strip()
    if raw_genre:
        genre = genre_id(raw_genre)
        if genre is None:
            fields["genre"] = "Unknown genre. See /api/genres for the list."

    year = None
    raw_year = request.args.get("year", "").strip()
    if raw_year:
        newest_year = datetime.now(timezone.utc).year + 1
        if raw_year.isdigit() and 1874 <= int(raw_year) <= newest_year:
            year = int(raw_year)
        else:
            fields["year"] = f"Use a year from 1874 to {newest_year}."

    min_rating = None
    raw_rating = request.args.get("min_rating", "").strip()
    if raw_rating:
        try:
            min_rating = float(raw_rating)
        except ValueError:
            min_rating = None
        if min_rating is None or not 0 <= min_rating <= 5:
            min_rating = None
            fields["min_rating"] = "Use a number from 0 to 5 (stars)."

    sort = request.args.get("sort", "").strip() or "popularity"
    if sort not in SORTS:
        fields["sort"] = "Use one of: " + ", ".join(SORTS) + "."

    if fields:
        return api_error("VALIDATION", "Please fix the highlighted fields.", 400, fields)

    try:
        return jsonify(discover_movies(genre, year, min_rating, sort, page))
    except TMDBError as error:
        return _tmdb_error(error)


@bp.get("/popular")
def popular_route():
    page = _read_page()
    if page is None:
        return _bad_page()
    try:
        return jsonify(popular_movies(page))
    except TMDBError as error:
        return _tmdb_error(error)


@bp.get("/<int:tmdb_id>")
def movie_details(tmdb_id):
    try:
        movie = get_or_fetch_movie(tmdb_id)
    except TMDBError as error:
        return _tmdb_error(error)
    body = movie_to_public(movie)
    body["distribution"] = rating_distribution(tmdb_id)
    return jsonify(body)


@bp.get("/<int:tmdb_id>/similar")
def similar_route(tmdb_id):
    page = _read_page()
    if page is None:
        return _bad_page()
    try:
        return jsonify(similar_movies(tmdb_id, page))
    except TMDBError as error:
        return _tmdb_error(error)


@bp.get("/<int:tmdb_id>/watch")
def watch_route(tmdb_id):
    region = (request.args.get("region") or DEFAULT_REGION).strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", region):
        return api_error("VALIDATION", "Invalid region.", 400, {"region": "Use a 2-letter country code, for example PH."})
    try:
        return jsonify(get_watch_providers(tmdb_id, region))
    except TMDBError as error:
        return _tmdb_error(error)