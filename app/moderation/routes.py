from datetime import datetime, timezone
from typing import Any

from flask import Blueprint, Response, g, jsonify, request
from sqlalchemy import func, select

from app.extensions import db
from app.models.moderation import AuditLog, Report
from app.models.review import Review  
from app.models.user import User
from app.utils.errors import ApiError, ValidationError
from app.utils.rbac import login_required, role_required
from app.utils.validators import validate_mod_action, validate_report

bp = Blueprint("moderation", __name__)

REPORT_STATUSES: set[str] = {"open", "dismissed", "actioned", "all"}
PROTECTED_ROLES: set[str] = {"moderator", "admin"}




def _get(model: Any, object_id: Any) -> Any:
    return db.session.get(model, object_id)


def _one(stmt: Any) -> Any:
    return db.session.scalar(stmt)


def _all(stmt: Any) -> list[Any]:
    return list(db.session.scalars(stmt).all())


def _make(model: Any, **values: Any) -> Any:
    return model(**values)


def _iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    return None


def _account_age_days(user: Any) -> int | None:
    created: Any = getattr(user, "created_at", None)
    if not isinstance(created, datetime):
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created).days


def _not_found(message: str) -> ApiError:
    return ApiError(message, status=404, code="NOT_FOUND")


def _parse_date(field: str, raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise ValidationError({field: "Use a date like 2026-12-31."}) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _report_dict(report: Any) -> dict[str, Any]:
    review: Any = _get(Review, report.review_id)
    author: Any = None
    if review is not None:
        author = _get(User, review.rating.user_id)

    count: Any = _one(
        select(func.count()).select_from(Report).where(Report.review_id == report.review_id)
    )

    review_info: dict[str, Any] | None = None
    if review is not None:
        review_body: Any = getattr(review, "body", None) or getattr(review, "text", None)
        review_info = {
            "id": review.id,
            "body": review_body,
            "isHidden": bool(review.is_hidden),
        }

    reporter: Any = _get(User, report.reporter_id)
    reporter_info: dict[str, Any] | None = None
    if reporter is not None:
        reporter_info = {"id": reporter.id, "username": getattr(reporter, "username", None)}

    author_info: dict[str, Any] | None = None
    if author is not None:
        author_info = {
            "id": author.id,
            "username": getattr(author, "username", None),
            "accountAgeDays": _account_age_days(author),
            "isSuspended": bool(getattr(author, "is_suspended", False)),
        }

    result: dict[str, Any] = {
        "id": report.id,
        "status": report.status,
        "reason": report.reason,
        "details": report.details,
        "createdAt": _iso(report.created_at),
        "resolvedAt": _iso(report.resolved_at),
        "reportCount": int(count or 0),
        "review": review_info,
        "author": author_info,
        "reporter": reporter_info,
    }
    return result


def _audit_dict(entry: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": entry.id,
        "moderatorId": entry.moderator_id,
        "action": entry.action,
        "targetType": entry.target_type,
        "targetId": entry.target_id,
        "reportId": entry.report_id,
        "note": entry.note,
        "createdAt": _iso(entry.created_at),
    }
    return result


# ---- user endpoint -------------------------------------------------------


@bp.post("/api/reviews/<int:review_id>/report")
@login_required
def report_review(review_id: int) -> tuple[Response, int]:
    clean = validate_report(request.get_json(silent=True))
    review: Any = _get(Review, review_id)
    if review is None or bool(review.is_hidden):
        raise _not_found("Review not found.")

    reporter_id = int(g.current_user.id)
    if int(review.rating.user_id) == reporter_id:
        raise ValidationError({"review": "You can't report your own review."})

    existing: Any = _one(
        select(Report).where(
            Report.review_id == review_id, Report.reporter_id == reporter_id
        )
    )
    if existing is not None:
        raise ApiError("You already reported this review.", status=409, code="CONFLICT")

    report: Any = _make(
        Report,
        review_id=review_id,
        reporter_id=reporter_id,
        reason=clean["reason"],
        details=clean["details"],
        status="open",
    )
    db.session.add(report)
    db.session.commit()
    return jsonify({"id": report.id, "status": "open"}), 201


# ---- moderator endpoints -------------------------------------------------


@bp.get("/api/mod/reports")
@role_required("moderator")
def list_reports() -> Response:
    status = request.args.get("status", "open")
    if status not in REPORT_STATUSES:
        raise ValidationError({"status": "Use open, dismissed, actioned, or all."})

    stmt: Any = select(Report)
    if status != "all":
        stmt = stmt.where(Report.status == status)
    stmt = stmt.order_by(Report.created_at.desc()).limit(100)

    rows: list[Any] = _all(stmt)
    reports: list[dict[str, Any]] = []
    for row in rows:
        reports.append(_report_dict(row))
    return jsonify({"reports": reports})


@bp.post("/api/mod/reports/<int:report_id>/action")
@role_required("moderator")
def act_on_report(report_id: int) -> Response:
    clean = validate_mod_action(request.get_json(silent=True))
    report: Any = _get(Report, report_id)
    if report is None:
        raise _not_found("Report not found.")
    if report.status != "open":
        raise ApiError("This report is already resolved.", status=409, code="CONFLICT")

    review: Any = _get(Review, report.review_id)
    if review is None:
        raise _not_found("Review not found.")

    action = clean["action"]
    moderator_id = int(g.current_user.id)
    now = datetime.now(timezone.utc)
    target_type = "review"
    target_id = int(review.id)

    if action == "hide":
        review.is_hidden = True
    elif action == "suspend":
        author: Any = _get(User, review.rating.user_id)
        if author is None:
            raise _not_found("Author not found.")
        if str(getattr(author, "role", "user")) in PROTECTED_ROLES:
            raise ApiError(
                "You can't suspend a moderator or admin.", status=403, code="FORBIDDEN"
            )
        author.is_suspended = True
        target_type = "user"
        target_id = int(author.id)

    affected: list[Any] = []
    new_status: str
    if action == "dismiss":
        affected.append(report)
        new_status = "dismissed"
    else:
        # hide and suspend settle every open report on this review
        affected = _all(
            select(Report).where(Report.review_id == review.id, Report.status == "open")
        )
        new_status = "actioned"

    for item in affected:
        item.status = new_status
        item.resolved_at = now
        item.resolved_by = moderator_id

    entry: Any = _make(
        AuditLog,
        moderator_id=moderator_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        report_id=report.id,
        note=clean["note"],
        created_at=now,
    )
    db.session.add(entry)
    db.session.commit()
    return jsonify({"id": report.id, "status": new_status, "action": action})


@bp.get("/api/mod/audit-log")
@role_required("moderator")
def audit_log() -> Response:
    stmt: Any = select(AuditLog)

    action = request.args.get("action")
    if action:
        stmt = stmt.where(AuditLog.action == action)

    moderator = request.args.get("moderator")
    if moderator:
        if not moderator.isdigit():
            raise ValidationError({"moderator": "Use a moderator user id."})
        stmt = stmt.where(AuditLog.moderator_id == int(moderator))

    date_from = _parse_date("from", request.args.get("from"))
    if date_from is not None:
        stmt = stmt.where(AuditLog.created_at >= date_from)

    date_to = _parse_date("to", request.args.get("to"))
    if date_to is not None:
        stmt = stmt.where(AuditLog.created_at <= date_to)

    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(200)

    rows: list[Any] = _all(stmt)
    entries: list[dict[str, Any]] = []
    for row in rows:
        entries.append(_audit_dict(row))
    return jsonify({"entries": entries})