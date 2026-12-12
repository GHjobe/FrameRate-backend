"""Email verification tokens (SEC-06).

A token is a random string that goes into a link. Only its hash is stored. It works once and
expires after VERIFY_TOKEN_HOURS. The link is emailed through Brevo (app/services/mailer.py). Without
Brevo settings, or if sending fails, it is printed to the console/log instead so you can still copy it.
"""
import hashlib
import math
import secrets
from datetime import timedelta

from flask import current_app

from app.extensions import db
from app.models import EmailVerification, User
from app.models.base import utcnow
from app.services.mailer import mail_configured, send_email, verification_email_bodies


class VerificationError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(value):
    """SQLite gives back naive datetimes; they are UTC."""
    return value if value.tzinfo else value.replace(tzinfo=utcnow().tzinfo)


def issue_token(user):
    """Create a fresh token (and retire the old ones) and return the raw value for the link."""
    db.session.query(EmailVerification).filter(
        EmailVerification.user_id == user.id, EmailVerification.used_at.is_(None)
    ).delete()
    raw = secrets.token_urlsafe(32)
    db.session.add(
        EmailVerification(
            user_id=user.id,
            token_hash=_hash(raw),
            expires_at=utcnow() + timedelta(hours=current_app.config["VERIFY_TOKEN_HOURS"]),
        )
    )
    db.session.commit()
    return raw


def verification_link(raw):
    cfg = current_app.config
    origins = cfg["CORS_ORIGINS"]
    base = cfg.get("FRONTEND_URL") or (origins[0] if origins else "http://localhost:5173")
    return f"{base}/verify?token={raw}"


def send_verification(user):
    """Issue a token and email the link. Never raises: a failed email must not break sign-up
    (the user can press "Resend" on the banner). Returns the raw token."""
    raw = issue_token(user)
    link = verification_link(raw)
    if mail_configured():
        text, page = verification_email_bodies(user.username, link)
        if send_email(user.email, "Verify your FrameRate email", text, page):
            current_app.logger.info("Verification email sent to %s", user.email)
            return raw
        current_app.logger.warning("Verification email NOT sent to %s; the link is printed below.", user.email)
    # Not configured (local development) or sending failed: fall back to the console.
    message = f"[email verification] To: {user.email}  Link: {link}"
    print(message, flush=True)
    current_app.logger.info(message)
    return raw


def seconds_until_resend(user):
    """0 when a new email may be sent, otherwise how many seconds to wait."""
    latest = (
        db.session.query(EmailVerification)
        .filter_by(user_id=user.id)
        .order_by(EmailVerification.created_at.desc())
        .first()
    )
    if latest is None:
        return 0
    wait = timedelta(seconds=current_app.config["VERIFY_RESEND_SECONDS"])
    remaining = _aware(latest.created_at) + wait - utcnow()
    return max(0, math.ceil(remaining.total_seconds()))


def verify_token(raw):
    """Mark the token's user as verified. Returns the user, or raises VerificationError."""
    record = db.session.query(EmailVerification).filter_by(token_hash=_hash(raw)).first()
    if record is None:
        raise VerificationError("INVALID_TOKEN", "This verification link is not valid.")
    user = db.session.get(User, record.user_id)
    if record.used_at is not None:
        if user.email_verified:  # the link was opened twice (a double click or a mail scanner)
            return user
        raise VerificationError("INVALID_TOKEN", "This verification link is not valid.")
    if _aware(record.expires_at) < utcnow():
        raise VerificationError("TOKEN_EXPIRED", "This verification link has expired. Ask for a new one.")
    record.used_at = utcnow()
    user.email_verified = True
    db.session.commit()
    return user
