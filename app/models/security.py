"""Tables for SEC-06 (one account per device, email verification) and SEC-07 (fake-rating cases)."""
from ..extensions import db
from .base import in_list, utcnow

CASE_STATUSES = ("open", "confirmed", "dismissed")


class Device(db.Model):
    """A browser, identified by a random cookie. Only the hash of the cookie value is stored."""

    __tablename__ = "devices"

    id = db.Column(db.Integer, primary_key=True)
    device_hash = db.Column(db.String(64), nullable=False, unique=True)
    blocked_attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    last_blocked_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    links = db.relationship("AccountDevice", back_populates="device", cascade="all, delete-orphan", passive_deletes=True)
    exception = db.relationship(
        "DeviceException", back_populates="device", uselist=False, cascade="all, delete-orphan", passive_deletes=True
    )


class AccountDevice(db.Model):
    """Which account used which device.

    shared=False is the account the device was registered for. A device can have only one of those
    (the partial unique index below). shared=True rows are extra accounts: a moderator-approved
    exception at sign-up, or an account that simply logged in on a device it did not register on.
    SEC-07 reads these rows to find accounts that share a device.
    """

    __tablename__ = "account_devices"

    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    shared = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("device_id", "user_id", name="uq_account_devices_device_user"),
        db.Index(
            "uq_account_devices_one_owner",
            "device_id",
            unique=True,
            sqlite_where=db.text("NOT shared"),
            postgresql_where=db.text("NOT shared"),
        ),
    )

    device = db.relationship("Device", back_populates="links")


class DeviceException(db.Model):
    """A moderator-approved shared device (a family laptop, a library computer)."""

    __tablename__ = "device_exceptions"

    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False, unique=True)
    approved_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    note = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    device = db.relationship("Device", back_populates="exception")


class SignupIp(db.Model):
    """The keyed hash of the network an account signed up from. Raw IP addresses are never stored."""

    __tablename__ = "signup_ips"

    id = db.Column(db.Integer, primary_key=True)
    ip_hash = db.Column(db.String(64), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (db.Index("ix_signup_ips_hash_created", "ip_hash", "created_at"),)


class EmailVerification(db.Model):
    """A one-time email verification token. Only its hash is stored."""

    __tablename__ = "email_verifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class SuspicionCase(db.Model):
    """One movie the fake-rating detector flagged. Its quarantined ratings wait here for a moderator."""

    __tablename__ = "suspicion_cases"

    id = db.Column(db.Integer, primary_key=True)
    tmdb_id = db.Column(db.Integer, db.ForeignKey("movies.tmdb_id", ondelete="CASCADE"), nullable=False, index=True)
    status = db.Column(db.String(16), nullable=False, default="open", server_default="open")
    score = db.Column(db.Integer, nullable=False)  # 0 to 100
    z_score = db.Column(db.Float, nullable=False)
    signals = db.Column(db.JSON, nullable=False)
    window_start = db.Column(db.DateTime(timezone=True), nullable=False)
    window_end = db.Column(db.DateTime(timezone=True), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    resolved_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    note = db.Column(db.Text, nullable=True)

    __table_args__ = (db.CheckConstraint(in_list("status", CASE_STATUSES), name="status_valid"),)

    ratings = db.relationship("SuspicionCaseRating", cascade="all, delete-orphan", passive_deletes=True)


class SuspicionCaseRating(db.Model):
    __tablename__ = "suspicion_case_ratings"

    case_id = db.Column(db.Integer, db.ForeignKey("suspicion_cases.id", ondelete="CASCADE"), primary_key=True)
    rating_id = db.Column(db.Integer, db.ForeignKey("ratings.id", ondelete="CASCADE"), primary_key=True)