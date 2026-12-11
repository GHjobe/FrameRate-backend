"""Settings that matter once the app is hosted: database URLs and running behind a proxy."""
import pytest

from app import create_app
from app.config import TestingConfig, _database_url


@pytest.mark.parametrize(
    "given,expected",
    [
        ("sqlite:///framerate.db", "sqlite:///framerate.db"),
        ("postgres://u:p@host:5432/db", "postgresql+psycopg2://u:p@host:5432/db"),
        ("postgresql://u:p@host:5432/db", "postgresql+psycopg2://u:p@host:5432/db"),
        ("postgresql+psycopg2://u:p@host:5432/db", "postgresql+psycopg2://u:p@host:5432/db"),
    ],
)
def test_database_url_is_tidied_for_sqlalchemy(monkeypatch, given, expected):
    monkeypatch.setenv("DATABASE_URL", given)
    assert _database_url() == expected


def test_a_missing_database_url_stays_missing(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert _database_url() is None  # check_settings() then stops the app with a clear message


def _ip_of(config_class):
    app = create_app(config_class)

    @app.get("/_ip")
    def _ip():
        from flask import request

        return request.remote_addr or ""

    return app.test_client().get("/_ip", headers={"X-Forwarded-For": "203.0.113.9"}).get_data(as_text=True)


def test_forwarded_headers_are_ignored_by_default():
    assert _ip_of(TestingConfig) != "203.0.113.9"  # nobody can fake their address when no proxy is expected


def test_behind_one_proxy_the_visitors_address_is_used():
    class Behind(TestingConfig):
        PROXY_HOPS = 1

    assert _ip_of(Behind) == "203.0.113.9"
