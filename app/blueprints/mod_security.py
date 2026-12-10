"""Moderator endpoints for SEC-06 (shared-device exceptions) and SEC-07 (fake-rating cases).

Same rules as the report endpoints in app/moderation/routes.py: moderator role, a required note,
and every action written to audit_log.
"""
from datetime import datetime, time, timedelta, timezone

from flask import Blueprint, g, jsonify, request

from app.extensions import db
from app.models import AuditLog, Device, Movie, Rating, SuspicionCase, User
from app.services.device_service import approve_exception, devices_for_moderators
from app.services.suspicion_service import DecisionError, decide_case
from app.utils.errors import ApiError, ValidationError
from app.utils.rbac import role_required

bp = Blueprint("mod_security", __name__, url_prefix="/api/mod")

CASE_FILTERS = ("open", "confirmed", "dismissed", "all")
MAX_NOTE = 1000


def _iso(value):
    return value.isoformat() if value is not None else None


def _note(data):
    """A required note, as in the report actions."""
    raw = data.get("note") if isinstance(data, dict) else None
    note = raw.strip() if isinstance(raw, str) else ""
    if not note:
        raise ValidationError({"note": "A note is required."})
    if len(note) > MAX_NOTE:
        raise ValidationError({"note": f"Note must be under {MAX_NOTE} characters."})
    return note


# ---- SEC-07: suspicion cases -----------------------------------------------------

DAILY_DAYS = 14  # how many days the dashboard chart covers


def _aware(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _daily_counts(tmdb_id, end):
    """Ratings the movie received on each of the last DAILY_DAYS days up to `end`, oldest first.
    Counts every rating whatever its status, so the spike that triggered the case is visible."""
    end = _aware(end)
    first_day = (end - timedelta(days=DAILY_DAYS - 1)).date()
    start = _aware(datetime.combine(first_day, time.min))
    counts = {first_day + timedelta(days=i): 0 for i in range(DAILY_DAYS)}
    rows = db.session.query(Rating.created_at).filter(Rating.tmdb_id == tmdb_id, Rating.created_at >= start).all()
    for (created,) in rows:
        day = _aware(created).date()
        if day in counts:
            counts[day] += 1
    return [{"date": day.isoformat(), "count": count} for day, count in counts.items()]


def _case_dict(case):
    movie = db.session.get(Movie, case.tmdb_id)
    ratings = []
    for link in case.ratings[:100]:
        rating = db.session.get(Rating, link.rating_id)
        if rating is None:
            continue
        user = db.session.get(User, rating.user_id)
        age = None
        if user is not None:  # how old the account was when it gave the rating
            age = max(0, (_aware(rating.created_at) - _aware(user.created_at)).days)
        ratings.append(
            {"ratingId": rating.id, "userId": rating.user_id, "username": user.username if user else None,
             "score": rating.score, "status": rating.status, "createdAt": _iso(rating.created_at),
             "accountAgeDays": age}
        )
    return {
        "id": case.id,
        "tmdbId": case.tmdb_id,
        "title": movie.title if movie else None,
        "year": movie.year if movie else None,
        "status": case.status,
        "score": case.score,
        "zScore": case.z_score,
        "signals": case.signals,
        "ratingCount": len(case.ratings),
        "ratings": ratings,
        "daily": _daily_counts(case.tmdb_id, case.window_end),
        "window": {"start": _iso(case.window_start), "end": _iso(case.window_end)},
        "createdAt": _iso(case.created_at),
        "resolvedAt": _iso(case.resolved_at),
        "resolvedBy": case.resolved_by,
        "note": case.note,
    }


@bp.get("/suspicion")
@role_required("moderator")
def list_suspicion():
    status = request.args.get("status", "open")
    if status not in CASE_FILTERS:
        raise ValidationError({"status": "Use open, confirmed, dismissed, or all."})
    query = db.session.query(SuspicionCase)
    if status != "all":
        query = query.filter(SuspicionCase.status == status)
    cases = query.order_by(SuspicionCase.score.desc(), SuspicionCase.created_at.desc()).limit(100).all()
    return jsonify({"cases": [_case_dict(c) for c in cases]})


@bp.post("/suspicion/<int:tmdb_id>/decision")
@role_required("moderator")
def suspicion_decision(tmdb_id):
    data = request.get_json(silent=True)
    decision = data.get("decision") if isinstance(data, dict) else None
    if decision not in ("confirm", "dismiss"):
        raise ValidationError({"decision": "Decision must be confirm or dismiss."})
    note = _note(data)
    try:
        case = decide_case(tmdb_id, decision, g.current_user.id, note)
    except DecisionError as error:
        raise ApiError(error.message, status=error.status, code=error.code) from None
    return jsonify(_case_dict(case))


# ---- SEC-06: shared-device exceptions ---------------------------------------------

def _device_dict(device):
    accounts = []
    for link in device.links:
        user = db.session.get(User, link.user_id)
        accounts.append({"userId": link.user_id, "username": user.username if user else None, "shared": link.shared})
    return {
        "id": device.id,
        "blockedAttempts": device.blocked_attempts,
        "lastBlockedAt": _iso(device.last_blocked_at),
        "accounts": accounts,
        "hasException": device.exception is not None,
        "exceptionNote": device.exception.note if device.exception else None,
    }


@bp.get("/devices")
@role_required("moderator")
def list_devices():
    """Devices that blocked someone, or already have an exception. ?all=1 lists every device."""
    devices = devices_for_moderators(include_all=request.args.get("all") == "1")
    return jsonify({"devices": [_device_dict(d) for d in devices]})


@bp.post("/device-exceptions")
@role_required("moderator")
def add_device_exception():
    data = request.get_json(silent=True)
    device_id = data.get("deviceId") if isinstance(data, dict) else None
    if not isinstance(device_id, int) or isinstance(device_id, bool):
        raise ValidationError({"deviceId": "Send the device id from GET /api/mod/devices."})
    note = _note(data)
    device = db.session.get(Device, device_id)
    if device is None:
        raise ApiError("Device not found.", status=404, code="NOT_FOUND")
    if device.exception is not None:
        raise ApiError("This device already has an exception.", status=409, code="CONFLICT")
    approve_exception(device, g.current_user.id, note)
    db.session.add(
        AuditLog(moderator_id=g.current_user.id, action="device_exception_add", target_type="device", target_id=device.id, note=note)
    )
    db.session.commit()
    db.session.refresh(device)
    return jsonify(_device_dict(device)), 201


@bp.delete("/device-exceptions/<int:device_id>")
@role_required("moderator")
def remove_device_exception(device_id):
    note = _note(request.get_json(silent=True))
    device = db.session.get(Device, device_id)
    if device is None or device.exception is None:
        raise ApiError("This device has no exception.", status=404, code="NOT_FOUND")
    db.session.delete(device.exception)
    db.session.add(
        AuditLog(moderator_id=g.current_user.id, action="device_exception_remove", target_type="device", target_id=device.id, note=note)
    )
    db.session.commit()
    db.session.refresh(device)
    return jsonify(_device_dict(device))
