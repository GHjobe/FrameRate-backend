"""Recommendations endpoint. Owner: Dev 6 (DATA-06)."""
from flask import Blueprint, jsonify, request, session

from app.api_errors import api_error
from app.services.recommendations import get_recommendations

bp = Blueprint("recommendations", __name__, url_prefix="/api/recommendations")


@bp.route("", methods=["GET"])
def list_recommendations():
    user_id = session.get("user_id")
    if not user_id:
        return api_error("UNAUTHORIZED", "Please log in first.", 401)

    limit = request.args.get("limit", default=10, type=int)
    if limit is None or limit < 1 or limit > 50:
        return api_error(
            "VALIDATION_ERROR",
            "Invalid limit parameter.",
            400,
            fields={"limit": "Must be an integer between 1 and 50."},
        )

    method = request.args.get("method", default="item")
    if method not in ("item", "user"):
        return api_error(
            "VALIDATION_ERROR",
            "Invalid method parameter.",
            400,
            fields={"method": "Must be 'item' or 'user'."},
        )

    items = get_recommendations(user_id=user_id, limit=limit, method=method)
    return jsonify({"method": method, "items": items}), 200