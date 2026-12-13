"""Ratings and the top-rated list, for example /api/movies/top-rated. Owner: Dev 5 (DATA-01, DATA-02)."""
from flask import Blueprint, jsonify, request, session

from app.api_errors import api_error
from app.extensions import db
from app.models.movie import Movie
from app.models.movie_stats import MovieStats
from app.models.rating import Rating
from app.services.stats_service import update_movie_score
from app.utils.gates import contribution_block
from app.services.tmdb import TMDBError, get_or_fetch_movie, movie_to_public

bp = Blueprint("ratings", __name__, url_prefix="/api")


def _serialize_rating(rating):
    return {
        "id": rating.id,
        "user_id": rating.user_id,
        "tmdb_id": rating.tmdb_id,
        "score": rating.score,
        "status": rating.status,
        "created_at": rating.created_at.isoformat(),
        "updated_at": rating.updated_at.isoformat(),
    }


@bp.route("/movies/top-rated", methods=["GET"])
def get_top_rated():
    """FrameRate's own ranking: movies that have ratings, best Bayesian score first.

    Optional ?page= (from 1, default 1) and ?per_page= (1 to 60, default 20) for the "see all" page.
    The answer is a plain list; a page shorter than per_page is the last one."""
    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", 20))
    except ValueError:
        page = per_page = 0
    if page < 1 or page > 500 or per_page < 1 or per_page > 60:
        return api_error(
            "VALIDATION", "Invalid paging.", 400,
            {"page": "Use a number from 1 to 500.", "per_page": "Use a number from 1 to 60."},
        )
    movies = (
        db.session.query(Movie)
        .join(MovieStats, Movie.tmdb_id == MovieStats.movie_id)
        .filter(MovieStats.total_votes > 0)
        # tmdb_id breaks ties, so the same movie never shows up on two pages
        .order_by(MovieStats.bayesian_rating.desc(), Movie.tmdb_id)
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    return jsonify([movie_to_public(m) for m in movies]), 200


@bp.route("/movies/<int:tmdb_id>/rating", methods=["PUT"])
def put_rating(tmdb_id):
    user_id = session.get("user_id")
    if not user_id:
        return api_error("UNAUTHORIZED", "Authentication required.", 401)
    blocked = contribution_block(user_id)  # SEC-06: verified, not suspended
    if blocked:
        return blocked

    # Validate whole integer score (1-5)
    data = request.get_json(silent=True)
    score = data.get("score") if isinstance(data, dict) else None
    if not isinstance(score, int) or isinstance(score, bool) or not (1 <= score <= 5):
        return api_error("VALIDATION", "Score must be an integer from 1 to 5.", 400, fields={"score": "Must be 1 to 5."})

    # Make sure the movie is in the local cache (fetches it from TMDB if needed)
    try:
        get_or_fetch_movie(tmdb_id)
    except TMDBError as error:
        return api_error(error.code, error.message, error.status)

    # Update existing rating or create a new one
    rating = Rating.query.filter_by(user_id=user_id, tmdb_id=tmdb_id).first()
    if rating:
        rating.score = score
        status_code = 200
    else:
        rating = Rating(user_id=user_id, tmdb_id=tmdb_id, score=score)
        db.session.add(rating)
        status_code = 201

    db.session.commit()
    update_movie_score(tmdb_id)
    return jsonify(_serialize_rating(rating)), status_code


@bp.route("/movies/<int:tmdb_id>/rating", methods=["DELETE"])
def delete_rating(tmdb_id):
    user_id = session.get("user_id")
    if not user_id:
        return api_error("UNAUTHORIZED", "Authentication required.", 401)

    rating = Rating.query.filter_by(user_id=user_id, tmdb_id=tmdb_id).first()
    if not rating:
        return api_error("NOT_FOUND", "Rating not found.", 404)

    db.session.delete(rating)
    db.session.commit()
    update_movie_score(tmdb_id)
    return jsonify({"message": "Rating deleted."}), 200