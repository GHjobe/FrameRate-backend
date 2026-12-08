"""SEC-06: one account per device, sign-up limits, email verification."""
import hashlib
import re
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import AccountDevice, AuditLog, Device, EmailVerification, SignupIp, User
from app.models.base import utcnow

PASSWORD = "Passw0rd123"


def register(client, n=1, ip=None):
    environ = {"REMOTE_ADDR": ip} if ip else {}
    return client.post(
        "/api/auth/register",
        json={"username": f"person{n}", "email": f"person{n}@example.com", "password": PASSWORD},
        environ_base=environ,
    )


def login_as(client, user):
    with client.session_transaction() as session:
        session["user_id"] = user.id


def link_in(capsys):
    """The verification link that register/resend printed to the console."""
    printed = capsys.readouterr().out
    return re.findall(r"token=([\w-]+)", printed)[-1]


# ---- one account per device ---------------------------------------------------------

def test_register_sets_a_device_cookie_and_stores_only_hashes(app, client):
    response = register(client, ip="203.0.113.7")
    assert response.status_code == 201
    cookie = client.get_cookie("fr_device")
    assert cookie is not None and cookie.value
    set_cookie = response.headers.getlist("Set-Cookie")
    device_header = next(h for h in set_cookie if h.startswith("fr_device="))
    assert "HttpOnly" in device_header and "SameSite=Lax" in device_header

    device = db.session.query(Device).one()
    assert device.device_hash != cookie.value and len(device.device_hash) == 64
    ip_row = db.session.query(SignupIp).one()
    assert "203.0.113.7" not in ip_row.ip_hash and len(ip_row.ip_hash) == 64
    link = db.session.query(AccountDevice).one()
    assert link.shared is False


def test_a_second_account_from_the_same_browser_is_blocked(client):
    assert register(client, 1).status_code == 201
    response = register(client, 2)
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "DEVICE_BLOCKED"
    assert db.session.query(User).count() == 1
    assert db.session.query(Device).one().blocked_attempts == 1


def test_another_browser_can_register(app, client):
    assert register(client, 1, ip="10.0.0.1").status_code == 201
    other_browser = app.test_client()
    assert register(other_browser, 2, ip="10.0.0.2").status_code == 201
    assert db.session.query(Device).count() == 2


def test_a_garbage_device_cookie_is_ignored(client):
    client.set_cookie("fr_device", "x")  # too short to be one of ours
    assert register(client).status_code == 201
    assert client.get_cookie("fr_device").value != "x"


def test_the_partial_unique_index_allows_only_one_owner_per_device(app, make_user):
    device = Device(device_hash="a" * 64)
    db.session.add(device)
    db.session.commit()
    first, second, third = make_user(), make_user(), make_user()
    db.session.add(AccountDevice(device_id=device.id, user_id=first.id, shared=False))
    db.session.add(AccountDevice(device_id=device.id, user_id=second.id, shared=True))  # extras are fine
    db.session.commit()
    from sqlalchemy.exc import IntegrityError

    db.session.add(AccountDevice(device_id=device.id, user_id=third.id, shared=False))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_a_moderator_exception_lets_a_shared_device_register_more_accounts(app, client, make_user):
    assert register(client, 1).status_code == 201
    assert register(client, 2).status_code == 409
    device = db.session.query(Device).one()

    moderator = make_user(role="moderator")
    mod_client = app.test_client()
    login_as(mod_client, moderator)

    listing = mod_client.get("/api/mod/devices").get_json()["devices"]
    assert listing[0]["id"] == device.id and listing[0]["blockedAttempts"] == 1
    assert listing[0]["accounts"][0]["username"] == "person1"

    no_note = mod_client.post("/api/mod/device-exceptions", json={"deviceId": device.id})
    assert no_note.status_code == 400
    approved = mod_client.post("/api/mod/device-exceptions", json={"deviceId": device.id, "note": "Dorm lab PC"})
    assert approved.status_code == 201
    assert mod_client.post("/api/mod/device-exceptions", json={"deviceId": device.id, "note": "again"}).status_code == 409

    assert register(client, 2).status_code == 201  # same browser, now allowed
    links = db.session.query(AccountDevice).filter_by(device_id=device.id).order_by(AccountDevice.id).all()
    assert [l.shared for l in links] == [False, True]

    entry = db.session.query(AuditLog).filter_by(action="device_exception_add").one()
    assert entry.moderator_id == moderator.id and entry.target_id == device.id and entry.note == "Dorm lab PC"

    removed = mod_client.delete(f"/api/mod/device-exceptions/{device.id}", json={"note": "No longer shared"})
    assert removed.status_code == 200 and removed.get_json()["hasException"] is False
    assert register(client, 3).status_code == 409  # blocked again


def test_device_endpoints_are_moderator_only(client, make_user):
    assert client.get("/api/mod/devices").status_code == 401
    login_as(client, make_user())
    assert client.get("/api/mod/devices").status_code == 403
    assert client.post("/api/mod/device-exceptions", json={"deviceId": 1, "note": "x"}).status_code == 403


# ---- sign-up limits per network ------------------------------------------------------

def test_too_many_signups_from_one_network_get_a_soft_429(app):
    app.config["SIGNUP_IP_LIMIT"] = 2
    results = [register(app.test_client(), n, ip="198.51.100.9").status_code for n in (1, 2, 3)]
    assert results == [201, 201, 429]
    body = register(app.test_client(), 4, ip="198.51.100.9").get_json()["error"]
    assert body["code"] == "SIGNUP_LIMITED" and "try again later" in body["message"].lower()
    assert register(app.test_client(), 5, ip="198.51.100.10").status_code == 201  # another network is fine


def test_the_network_limit_resets_after_the_window(app):
    app.config["SIGNUP_IP_LIMIT"] = 1
    assert register(app.test_client(), 1, ip="198.51.100.9").status_code == 201
    assert register(app.test_client(), 2, ip="198.51.100.9").status_code == 429
    old = utcnow() - timedelta(hours=app.config["SIGNUP_IP_WINDOW_HOURS"] + 1)
    db.session.query(SignupIp).update({"created_at": old})
    db.session.commit()
    assert register(app.test_client(), 3, ip="198.51.100.9").status_code == 201


def test_login_links_the_browser_to_the_account_without_blocking(app, client):
    assert register(client, 1).status_code == 201
    other = app.test_client()
    assert register(other, 2, ip="10.0.0.2").status_code == 201
    # person2 logs in on person1's browser: allowed, and recorded as a shared device
    response = client.post("/api/auth/login", json={"email": "person2", "password": PASSWORD})
    assert response.status_code == 200
    shared = db.session.query(AccountDevice).filter_by(shared=True).all()
    assert len(shared) == 1 and shared[0].user_id == db.session.query(User).filter_by(username="person2").one().id


# ---- email verification ---------------------------------------------------------------

def test_register_prints_a_verification_link(client, capsys):
    register(client)
    out = capsys.readouterr().out
    assert "person1@example.com" in out and "/verify?token=" in out
    token = re.findall(r"token=([\w-]+)", out)[-1]
    record = db.session.query(EmailVerification).one()
    assert record.token_hash == hashlib.sha256(token.encode()).hexdigest()  # only the hash is stored
    assert record.token_hash != token


def test_verify_marks_the_email_verified_without_a_login(app, client, capsys):
    register(client)
    token = link_in(capsys)
    stranger = app.test_client()  # the link may be opened in another browser
    response = stranger.post("/api/auth/verify", json={"token": token})
    assert response.status_code == 200 and response.get_json()["emailVerified"] is True
    assert db.session.query(User).one().email_verified is True
    # opening the same link again is harmless
    assert stranger.post("/api/auth/verify", json={"token": token}).status_code == 200


def test_verify_rejects_bad_expired_and_missing_tokens(app, client, capsys):
    register(client)
    token = link_in(capsys)
    assert client.post("/api/auth/verify", json={}).get_json()["error"]["code"] == "VALIDATION"
    bad = client.post("/api/auth/verify", json={"token": "nope"})
    assert bad.status_code == 400 and bad.get_json()["error"]["code"] == "INVALID_TOKEN"

    db.session.query(EmailVerification).update({"expires_at": utcnow() - timedelta(minutes=1)})
    db.session.commit()
    expired = client.post("/api/auth/verify", json={"token": token})
    assert expired.status_code == 400 and expired.get_json()["error"]["code"] == "TOKEN_EXPIRED"
    assert db.session.query(User).one().email_verified is False


def test_resend_has_a_cooldown_and_replaces_the_old_link(client, capsys):
    register(client)
    first = link_in(capsys)
    cooldown = client.post("/api/auth/resend")
    assert cooldown.status_code == 429 and cooldown.get_json()["error"]["code"] == "RATE_LIMITED"
    assert int(cooldown.headers["Retry-After"]) > 0

    db.session.query(EmailVerification).update({"created_at": utcnow() - timedelta(minutes=5)})
    db.session.commit()
    sent = client.post("/api/auth/resend")
    assert sent.status_code == 200 and sent.get_json()["sent"] is True
    second = link_in(capsys)
    assert second != first
    assert client.post("/api/auth/verify", json={"token": first}).status_code == 400  # old link is dead
    assert client.post("/api/auth/verify", json={"token": second}).status_code == 200
    assert client.post("/api/auth/resend").get_json()["sent"] is False  # already verified


def test_resend_needs_a_login(client):
    assert client.post("/api/auth/resend").status_code == 401


# ---- unverified users cannot rate or review ----------------------------------------------

def test_unverified_users_cannot_rate_or_review(client, monkeypatch):
    register(client)
    rating = client.put("/api/movies/27205/rating", json={"score": 5})
    assert rating.status_code == 403 and rating.get_json()["error"]["code"] == "EMAIL_NOT_VERIFIED"
    review = client.post("/api/movies/27205/reviews", json={"body": "Great"})
    assert review.status_code == 403 and review.get_json()["error"]["code"] == "EMAIL_NOT_VERIFIED"


def test_verified_users_can_rate_and_suspended_ones_cannot(client, monkeypatch):
    monkeypatch.setattr("app.blueprints.ratings.get_or_fetch_movie", lambda tmdb_id: None)
    from app.models import Movie

    db.session.add(Movie(tmdb_id=27205, title="Inception"))
    db.session.commit()
    register(client)
    user = db.session.query(User).one()
    user.email_verified = True
    db.session.commit()
    assert client.put("/api/movies/27205/rating", json={"score": 5}).status_code == 201

    user.is_suspended = True
    db.session.commit()
    blocked = client.put("/api/movies/27205/rating", json={"score": 1})
    assert blocked.status_code == 403 and blocked.get_json()["error"]["code"] == "ACCOUNT_SUSPENDED"
    assert client.delete("/api/movies/27205/rating").status_code == 200  # cleaning up your own data stays allowed