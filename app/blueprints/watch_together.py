from flask import Blueprint, jsonify, request, session

from app.api_errors import api_error
from app.extensions import db
from app.models.movie import Movie
from app.models.user import User
from app.services.watch_together import (
    add_movie_to_group_queue,
    get_compatibility,
    get_watch_together_movies,
)

bp = Blueprint("watch_together", __name__, url_prefix="/api")


@bp.route("/compatibility/<int:user_id>", methods=["GET"])
def compatibility(user_id):
    current_user_id = session.get("user_id")
    if not current_user_id:
        return api_error("UNAUTHORIZED", "Please log in first.", 401)

    target = db.session.get(User, user_id)
    if not target:
        return api_error("NOT_FOUND", "User not found.", 404)

    data = get_compatibility(current_user_id, user_id)
    data["username"] = target.username
    return jsonify(data), 200


@bp.route("/watch-together", methods=["POST"])
def watch_together():
    current_user_id = session.get("user_id")
    if not current_user_id:
        return api_error("UNAUTHORIZED", "Please log in first.", 401)

    body = request.get_json(silent=True) or {}
    user_ids = body.get("user_ids")
    strategy = body.get("strategy", "least_misery")

    if not isinstance(user_ids, list) or not (2 <= len(user_ids) <= 8):
        return api_error("VALIDATION_ERROR", "user_ids must have 2 to 8 users.", 400)

    if len(set(user_ids)) != len(user_ids):
        return api_error("VALIDATION_ERROR", "user_ids must not have duplicates.", 400)

    if strategy not in ("least_misery", "average"):
        return api_error("VALIDATION_ERROR", "Strategy must be least_misery or average.", 400)

    items = get_watch_together_movies(user_ids=user_ids, strategy=strategy)
    return jsonify({"strategy": strategy, "items": items}), 200


@bp.route("/watch-together/queue", methods=["POST"])
def watch_together_queue():
    current_user_id = session.get("user_id")
    if not current_user_id:
        return api_error("UNAUTHORIZED", "Please log in first.", 401)

    body = request.get_json(silent=True) or {}
    user_ids = body.get("user_ids")
    tmdb_id = body.get("tmdb_id")

    if not isinstance(user_ids, list) or not (2 <= len(user_ids) <= 8):
        return api_error("VALIDATION_ERROR", "user_ids must have 2 to 8 users.", 400)

    if not db.session.get(Movie, tmdb_id):
        return api_error("NOT_FOUND", "Movie not found.", 404)

    added = add_movie_to_group_queue(user_ids=user_ids, tmdb_id=tmdb_id)
    return jsonify({"tmdb_id": tmdb_id, "added_user_ids": added}), 200