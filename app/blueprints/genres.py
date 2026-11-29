"""Genre list for the filters. Owner: Dev 3 (API-06)."""
from flask import Blueprint, jsonify

from app.services.discovery import list_genres

bp = Blueprint("genres", __name__, url_prefix="/api")


@bp.get("/genres")
def genres_route():
    return jsonify(genres=list_genres())