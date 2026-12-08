"""One account per device and hashed-IP sign-up limits (SEC-06).

How it works
- The first time a browser registers, it gets a random value in a cookie (fr_device). Only the
  SHA-256 hash of that value is stored, so a database leak cannot be turned back into cookies.
- A device can own one account. A second registration from the same browser is answered with
  DEVICE_BLOCKED (409), unless a moderator approved the device as a shared one.
- Each sign-up also stores a keyed hash (HMAC with SECRET_KEY) of the network address. Too many
  sign-ups from one network in a day get a soft SIGNUP_LIMITED (429): try again later, no ban.
- Raw IP addresses are never stored.

Limits to be honest about: clearing cookies or using another browser gives a new device ID. The
network limit and the shared-device / shared-network signals in SEC-07 are what cover that.

Hook points in the register route (blueprints/auth.py):
    guard = check_registration_allowed()            # before creating the user; may raise
    create_user(..., on_created=guard.link)         # links the device and network in the same commit
    attach_device_cookie(response, guard)           # on the response
And in login: record_login_device(user) and attach_device_cookie(response, ...).
"""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from flask import current_app, request
from sqlalchemy import func

from app.extensions import db
from app.models import AccountDevice, Device, DeviceException, SignupIp
from app.models.base import utcnow

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,100}$")


class RegistrationBlocked(Exception):
    """Registration is refused. Carries the API error code, message and HTTP status."""

    def __init__(self, code, message, status):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def hash_ip(ip):
    """A keyed hash, because plain hashes of IPv4 addresses can be reversed by trying every address."""
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, (ip or "unknown").encode(), hashlib.sha256).hexdigest()


class DeviceGuard:
    """What the request told us about the browser. Created by check_registration_allowed()."""

    def __init__(self, token, device, ip_hash_value):
        self.token = token  # the raw cookie value to send back (new, or the one the browser had)
        self.device = device  # the Device row, or None when this browser has never been seen
        self.ip_hash = ip_hash_value
        self.has_exception = device is not None and device.exception is not None

    def link(self, user):
        """Store the device and network for a brand-new user. Adds rows only; the caller commits."""
        device = self.device
        if device is None:
            device = Device(device_hash=hash_token(self.token))
            db.session.add(device)
            db.session.flush()
            self.device = device
        shared = self.has_exception or any(not link.shared for link in device.links)
        db.session.add(AccountDevice(device_id=device.id, user_id=user.id, shared=shared))
        db.session.add(SignupIp(ip_hash=self.ip_hash, user_id=user.id))


def _read_cookie():
    raw = request.cookies.get(current_app.config["DEVICE_COOKIE_NAME"], "")
    return raw if _TOKEN_RE.match(raw) else None


def inspect_device():
    """Look at the device cookie without changing anything."""
    token = _read_cookie()
    device = None
    if token:
        device = db.session.query(Device).filter_by(device_hash=hash_token(token)).first()
    return DeviceGuard(token or secrets.token_urlsafe(32), device, hash_ip(request.remote_addr))


def check_registration_allowed():
    """Return a DeviceGuard, or raise RegistrationBlocked (DEVICE_BLOCKED 409 / SIGNUP_LIMITED 429)."""
    guard = inspect_device()
    config = current_app.config

    owns_account = guard.device is not None and any(not link.shared for link in guard.device.links)
    if owns_account and not guard.has_exception:
        guard.device.blocked_attempts += 1
        guard.device.last_blocked_at = utcnow()
        db.session.commit()  # keep the count even though the request fails
        raise RegistrationBlocked(
            "DEVICE_BLOCKED",
            "This device already has an account. Log in instead. "
            "If you share this device with someone, contact support.",
            409,
        )

    # An approved shared device is also exempt from the network limit, because the people using
    # it are on the same network by definition.
    if not guard.has_exception:
        since = utcnow() - timedelta(hours=config["SIGNUP_IP_WINDOW_HOURS"])
        recent = (
            db.session.query(func.count(SignupIp.id))
            .filter(SignupIp.ip_hash == guard.ip_hash, SignupIp.created_at >= since)
            .scalar()
        )
        if recent >= config["SIGNUP_IP_LIMIT"]:
            raise RegistrationBlocked(
                "SIGNUP_LIMITED",
                "We've had a lot of sign-ups from your network recently. Please try again later.",
                429,
            )
    return guard


def record_login_device(user):
    """Remember that this user logged in on this browser, so SEC-07 can see accounts that share one.

    Returns the DeviceGuard so the route can set the cookie. Never blocks a login.
    """
    guard = inspect_device()
    device = guard.device
    if device is None:
        device = Device(device_hash=hash_token(guard.token))
        db.session.add(device)
        db.session.flush()
        guard.device = device
    linked = db.session.query(AccountDevice).filter_by(device_id=device.id, user_id=user.id).first()
    if linked is None:
        db.session.add(AccountDevice(device_id=device.id, user_id=user.id, shared=True))
    db.session.commit()
    return guard


def attach_device_cookie(response, guard):
    config = current_app.config
    response.set_cookie(
        config["DEVICE_COOKIE_NAME"],
        guard.token,
        max_age=int(timedelta(days=config["DEVICE_COOKIE_DAYS"]).total_seconds()),
        httponly=True,
        secure=config["SESSION_COOKIE_SECURE"],
        samesite="Lax",
    )
    return response


# ---- moderator side ---------------------------------------------------------------

def approve_exception(device, moderator_id, note):
    db.session.add(DeviceException(device_id=device.id, approved_by=moderator_id, note=note))


def devices_for_moderators(include_all=False, limit=100):
    """Devices that blocked someone or have an exception (or every device, when include_all)."""
    query = db.session.query(Device)
    if not include_all:
        has_exception = db.session.query(DeviceException.device_id).filter(DeviceException.device_id == Device.id).exists()
        query = query.filter((Device.blocked_attempts > 0) | has_exception)
    return query.order_by(Device.last_blocked_at.desc().nulls_last(), Device.id.desc()).limit(limit).all()