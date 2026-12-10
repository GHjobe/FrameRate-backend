import json
from typing import Any

from flask import Blueprint, Response, g, jsonify, request
from sqlalchemy import select

from app.extensions import db
from app.models.preferences import UserPreferences as UserPreference
from app.utils.rbac import login_required
from app.utils.validators import validate_preferences

bp = Blueprint("preferences", __name__)

ONBOARDING_OPTIONS: dict[str, list[dict[str, str]]] = {
    "genres": [
        {"id": "action", "label": "Action"},
        {"id": "comedy", "label": "Comedy"},
        {"id": "drama", "label": "Drama"},
        {"id": "horror", "label": "Horror"},
        {"id": "romance", "label": "Romance"},
        {"id": "scifi", "label": "Sci-Fi"},
        {"id": "thriller", "label": "Thriller"},
        {"id": "animation", "label": "Animation"},
        {"id": "documentary", "label": "Documentary"},
        {"id": "fantasy", "label": "Fantasy"},
    ],
    "services": [
        {"id": "netflix", "label": "Netflix"},
        {"id": "disney", "label": "Disney+"},
        {"id": "prime", "label": "Prime Video"},
        {"id": "hbo", "label": "Max"},
        {"id": "apple", "label": "Apple TV+"},
        {"id": "viu", "label": "Viu"},
    ],
    "regions": [
        {"id": "PH", "label": "Philippines"},
        {"id": "US", "label": "United States"},
        {"id": "GB", "label": "United Kingdom"},
        {"id": "JP", "label": "Japan"},
        {"id": "KR", "label": "South Korea"},
        {"id": "AU", "label": "Australia"},
    ],
    "languages": [
        {"id": "en", "label": "English"},
        {"id": "tl", "label": "Filipino"},
        {"id": "ja", "label": "Japanese"},
        {"id": "ko", "label": "Korean"},
        {"id": "es", "label": "Spanish"},
    ],
}

DEFAULTS: dict[str, Any] = {
    "genres": [],
    "services": [],
    "region": "PH",
    "language": "en",
    "blurSpoilers": True,
}


def _as_list(raw: Any) -> list[str]:
    """The columns are JSON, so they come back as lists. Older rows may hold a JSON string."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    return [item for item in raw if isinstance(item, str)] if isinstance(raw, list) else []


def _serialize(pref: Any, user: Any) -> dict[str, Any]:
    """onboardingCompleted lives on the user (it is also in GET /api/auth/me), not on the preferences row."""
    completed = bool(user.onboarding_completed)
    if pref is None:
        return {**DEFAULTS, "genres": [], "services": [], "onboardingCompleted": completed}
    return {
        "genres": _as_list(pref.genres),
        "services": _as_list(pref.services),
        "region": pref.region,
        "language": pref.language,
        "blurSpoilers": pref.blur_spoilers,
        "onboardingCompleted": completed,
    }


def _get_pref(user_id: int) -> Any:
    return db.session.scalar(select(UserPreference).filter_by(user_id=user_id))


@bp.get("/api/onboarding/options")
def onboarding_options() -> Response:
    return jsonify(ONBOARDING_OPTIONS)


@bp.get("/api/preferences")
@login_required
def get_preferences() -> Response:
    user_id = int(g.current_user.id)
    return jsonify(_serialize(_get_pref(user_id), g.current_user))


@bp.put("/api/preferences")
@login_required
def put_preferences() -> Response:
    clean = validate_preferences(request.get_json(silent=True))
    user_id = int(g.current_user.id)
    pref: Any = _get_pref(user_id)
    if pref is None:
        pref = UserPreference()
        pref.user_id = user_id
        db.session.add(pref)
    pref.genres = clean["genres"]
    pref.services = clean["services"]
    pref.region = clean["region"]
    pref.language = clean["language"]
    pref.blur_spoilers = clean["blurSpoilers"]
    g.current_user.onboarding_completed = True  # saving (or skipping) onboarding finishes it
    db.session.commit()
    return jsonify(_serialize(pref, g.current_user))