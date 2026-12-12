"""Verification emails: sent through Brevo when configured, printed otherwise, and never able to break sign-up."""
from unittest.mock import patch

import requests

from app.extensions import db
from app.models import User
from app.services import mailer
from app.services.verification_service import send_verification, verification_link


def configure(app, **extra):
    app.config.update(BREVO_API_KEY="xkeysib-test", MAIL_SENDER_EMAIL="framerate@example.com", **extra)


class FakeResponse:
    def __init__(self, status=201, text="{}"):
        self.status_code, self.text = status, text


def user(make_user):
    return make_user(username="maria", email="maria@example.com")


def test_not_configured_prints_the_link_and_sends_nothing(app, make_user, capsys):
    with patch("app.services.mailer.requests.post") as post:
        send_verification(user(make_user))
    post.assert_not_called()
    assert "/verify?token=" in capsys.readouterr().out


def test_configured_sends_one_email_to_brevo(app, make_user, capsys):
    configure(app)
    with patch("app.services.mailer.requests.post", return_value=FakeResponse(201)) as post:
        raw = send_verification(user(make_user))
    assert post.call_count == 1
    args, kwargs = post.call_args
    assert args[0] == "https://api.brevo.com/v3/smtp/email"
    assert kwargs["headers"]["api-key"] == "xkeysib-test"
    body = kwargs["json"]
    assert body["to"] == [{"email": "maria@example.com"}]
    assert body["sender"]["email"] == "framerate@example.com"
    assert f"/verify?token={raw}" in body["textContent"] and f"/verify?token={raw}" in body["htmlContent"]
    assert kwargs["timeout"] == app.config["MAIL_TIMEOUT"]
    assert raw not in capsys.readouterr().out  # a delivered link is not also dumped into the logs


def test_a_rejected_email_falls_back_to_the_console(app, make_user, capsys):
    configure(app)
    with patch("app.services.mailer.requests.post", return_value=FakeResponse(400, '{"message":"sender not valid"}')):
        raw = send_verification(user(make_user))
    assert f"/verify?token={raw}" in capsys.readouterr().out


def test_a_network_error_does_not_raise(app, make_user, capsys):
    configure(app)
    with patch("app.services.mailer.requests.post", side_effect=requests.ConnectTimeout("slow")):
        raw = send_verification(user(make_user))
    assert raw and "/verify?token=" in capsys.readouterr().out


def test_registering_still_works_when_brevo_is_down(app, client):
    configure(app)
    with patch("app.services.mailer.requests.post", side_effect=requests.ConnectionError("down")):
        r = client.post("/api/auth/register", json={"username": "newbie", "email": "newbie@example.com", "password": "Passw0rd123"})
    assert r.status_code == 201
    assert db.session.query(User).filter_by(username="newbie").one().email_verified is False


def test_registering_sends_exactly_one_email(app, client):
    configure(app)
    with patch("app.services.mailer.requests.post", return_value=FakeResponse(201)) as post:
        client.post("/api/auth/register", json={"username": "newbie", "email": "newbie@example.com", "password": "Passw0rd123"})
        assert post.call_count == 1


def test_link_uses_frontend_url_when_set(app):
    app.config["FRONTEND_URL"] = "https://framerate.onrender.com"
    assert verification_link("abc") == "https://framerate.onrender.com/verify?token=abc"


def test_email_html_escapes_the_username(app):
    _, page = mailer.verification_email_bodies("<script>x</script>", "https://x.test/verify?token=a&b=1")
    assert "<script>" not in page and "&amp;b=1" in page


def test_tests_never_pick_up_a_real_key_from_env(app):
    from app.config import TestingConfig
    assert TestingConfig.BREVO_API_KEY is None
