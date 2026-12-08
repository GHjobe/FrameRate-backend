"""Runs the fake-rating detector against the database (SEC-07).

The scoring itself is the pure code in suspicion.py. This file does the database work around it:
gather each movie's recent ratings, score them, quarantine the risky ones, open a case for a
moderator, and apply the moderator's decision.

What 'quarantine' touches: when a movie's score reaches the threshold, only the window's ratings that
carry a personal risk flag (an account under 7 days old, or one sharing a device or network with
another rater) are set to status 'quarantined'. Everyone else's rating on that movie stays active,
so a real release-night crowd is not swept up with the fakes. Stats and rankings count only
'active' ratings, so the movie's score is recalculated right after.
"""
from datetime import timedelta

from flask import current_app
from sqlalchemy import func

from app.extensions import db
from app.models import (
    AccountDevice,
    AuditLog,
    Rating,
    SignupIp,
    SuspicionCase,
    SuspicionCaseRating,
    User,
)
from app.models.base import utcnow
from app.services.stats_service import update_movie_score
from app.services.suspicion import MIN_RATINGS, RatingObs, score_movie

BASELINE_DAYS = 30


def _aware(value):
    return value if value.tzinfo else value.replace(tzinfo=utcnow().tzinfo)


def _baseline_counts(tmdb_id, window_start):
    """Active ratings per day for the 30 days before the window, zeros included."""
    start = window_start - timedelta(days=BASELINE_DAYS)
    rows = (
        db.session.query(Rating.created_at)
        .filter(Rating.tmdb_id == tmdb_id, Rating.status == "active", Rating.created_at >= start, Rating.created_at < window_start)
        .all()
    )
    counts = [0] * BASELINE_DAYS
    for (created,) in rows:
        day = int((window_start - _aware(created)).total_seconds() // 86400)
        counts[min(max(day, 0), BASELINE_DAYS - 1)] += 1
    return counts


def _dismissed_rating_ids():
    """Ratings a moderator already cleared. They are not scored again, or the movie would be re-flagged forever."""
    rows = (
        db.session.query(SuspicionCaseRating.rating_id)
        .join(SuspicionCase, SuspicionCase.id == SuspicionCaseRating.case_id)
        .filter(SuspicionCase.status == "dismissed")
        .all()
    )
    return {r[0] for r in rows}


def _links(user_ids):
    devices, networks = {}, {}
    if not user_ids:
        return devices, networks
    for user_id, device_id in db.session.query(AccountDevice.user_id, AccountDevice.device_id).filter(
        AccountDevice.user_id.in_(user_ids)
    ):
        devices.setdefault(user_id, set()).add(device_id)
    for user_id, ip_hash in db.session.query(SignupIp.user_id, SignupIp.ip_hash).filter(SignupIp.user_id.in_(user_ids)):
        networks.setdefault(user_id, set()).add(ip_hash)
    return devices, networks


def run_detection(now=None, window_hours=None, threshold=None):
    """Score every movie with enough recent ratings and quarantine the ones over the threshold.

    Returns a list of dicts, one per movie that was scored over the threshold.
    """
    config = current_app.config
    now = now or utcnow()
    window_hours = window_hours or config["SUSPICION_WINDOW_HOURS"]
    threshold = threshold if threshold is not None else config["SUSPICION_THRESHOLD"]
    window_start = now - timedelta(hours=window_hours)

    # Movies with enough recent active ratings to be worth scoring.
    candidates = [
        row[0]
        for row in db.session.query(Rating.tmdb_id)
        .filter(Rating.status == "active", Rating.created_at >= window_start, Rating.created_at <= now)
        .group_by(Rating.tmdb_id)
        .having(func.count(Rating.id) >= MIN_RATINGS)
        .all()
    ]
    cleared = _dismissed_rating_ids()
    flagged_movies = []

    for tmdb_id in candidates:
        rows = (
            db.session.query(Rating, User.created_at)
            .join(User, User.id == Rating.user_id)
            .filter(Rating.tmdb_id == tmdb_id, Rating.status == "active", Rating.created_at >= window_start, Rating.created_at <= now)
            .all()
        )
        rows = [(rating, joined) for rating, joined in rows if rating.id not in cleared]
        if len(rows) < MIN_RATINGS:
            continue

        devices, networks = _links({rating.user_id for rating, _ in rows})
        observations = [
            RatingObs(
                rating_id=rating.id,
                user_id=rating.user_id,
                score=rating.score,
                account_age_days=max(0.0, (_aware(rating.created_at) - _aware(joined)).total_seconds() / 86400),
                device_ids=frozenset(devices.get(rating.user_id, ())),
                network_ids=frozenset(networks.get(rating.user_id, ())),
            )
            for rating, joined in rows
        ]
        result = score_movie(observations, _baseline_counts(tmdb_id, window_start))
        if result.score < threshold or not result.flagged_rating_ids:
            continue

        by_id = {rating.id: rating for rating, _ in rows}
        for rating_id in result.flagged_rating_ids:
            by_id[rating_id].status = "quarantined"

        case = db.session.query(SuspicionCase).filter_by(tmdb_id=tmdb_id, status="open").first()
        if case is None:
            case = SuspicionCase(
                tmdb_id=tmdb_id, status="open", score=result.score, z_score=result.z,
                signals=result.signals, window_start=window_start, window_end=now,
            )
            db.session.add(case)
            db.session.flush()
        else:  # a later run found more fakes on a movie that is already waiting for review
            case.score = max(case.score, result.score)
            case.z_score = max(case.z_score, result.z)
            case.signals = result.signals
            case.window_end = now
        existing = {r.rating_id for r in case.ratings}
        for rating_id in result.flagged_rating_ids:
            if rating_id not in existing:
                db.session.add(SuspicionCaseRating(case_id=case.id, rating_id=rating_id))
        db.session.commit()
        update_movie_score(tmdb_id)  # quarantined ratings no longer count
        flagged_movies.append(
            {"tmdb_id": tmdb_id, "case_id": case.id, "score": result.score, "quarantined": len(result.flagged_rating_ids)}
        )
    return flagged_movies


class DecisionError(Exception):
    def __init__(self, code, message, status):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def decide_case(tmdb_id, decision, moderator_id, note):
    """Apply a moderator's decision to the movie's open case.

    confirm: the quarantined ratings become 'removed' (gone for good).
    dismiss: they go back to 'active' and are never scored again.
    Either way an audit_log entry is written in the same commit.
    """
    case = db.session.query(SuspicionCase).filter_by(tmdb_id=tmdb_id, status="open").first()
    if case is None:
        raise DecisionError("NOT_FOUND", "There is no open suspicion case for this movie.", 404)

    new_rating_status = "removed" if decision == "confirm" else "active"
    rating_ids = [r.rating_id for r in case.ratings]
    if rating_ids:
        # Only touch ratings still in quarantine: a user may have deleted theirs in the meantime.
        db.session.query(Rating).filter(Rating.id.in_(rating_ids), Rating.status == "quarantined").update(
            {"status": new_rating_status}, synchronize_session=False
        )
    case.status = "confirmed" if decision == "confirm" else "dismissed"
    case.resolved_at = utcnow()
    case.resolved_by = moderator_id
    case.note = note
    db.session.add(
        AuditLog(
            moderator_id=moderator_id,
            action=f"suspicion_{decision}",
            target_type="movie",
            target_id=tmdb_id,
            note=note,
        )
    )
    db.session.commit()
    update_movie_score(tmdb_id)
    return case