import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent  # the repo root
load_dotenv(BASE_DIR / ".env")


def _origins():
    raw = os.getenv("CORS_ORIGINS", "")
    return [o.strip() for o in raw.split(",") if o.strip()]


def _int(name):
    """A whole number from .env, or None when the line is missing or not a number."""
    value = os.getenv(name, "")
    return int(value) if value.isdigit() else None


def _database_url():
    """DATABASE_URL, tidied for SQLAlchemy. Hosts hand out postgres://... or postgresql://...;
    SQLAlchemy 2 wants the driver named, so both become postgresql+psycopg2://..."""
    url = os.getenv("DATABASE_URL")
    if url and url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url and url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


class Config:
    # Every value below comes from .env. There are no fallbacks here: see check_settings().
    SECRET_KEY = os.getenv("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = _database_url()
    CORS_ORIGINS = _origins()

    # TMDB (API-03). The token is optional at startup; without it the movie routes
    # answer with a clear TMDB_NOT_CONFIGURED error.
    TMDB_READ_TOKEN = os.getenv("TMDB_READ_TOKEN")
    TMDB_BASE_URL = os.getenv("TMDB_BASE_URL")
    TMDB_IMAGE_BASE = os.getenv("TMDB_IMAGE_BASE")
    TMDB_TIMEOUT = _int("TMDB_TIMEOUT")  # seconds to wait for TMDB
    MOVIE_CACHE_DAYS = _int("MOVIE_CACHE_DAYS")  # how long cached movie details count as fresh
    WATCH_CACHE_HOURS = _int("WATCH_CACHE_HOURS")  # how long streaming availability stays cached
    LIST_CACHE_MINUTES = _int("LIST_CACHE_MINUTES")  # how long popular, discover and search lists stay cached

    # Login sessions (API-04)
    SESSION_LIFETIME_DAYS = _int("SESSION_LIFETIME_DAYS")  # how long a login lasts
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "").lower() == "true"  # true only on https

    # How many proxies sit between the visitor and this app (0 when running locally). With a hosting
    # platform in front, set it to 1 so request.remote_addr is the visitor and not the proxy.
    PROXY_HOPS = _int("PROXY_HOPS") or 0

    # Background jobs (SEC-07). Off unless .env says SCHEDULER_ENABLED=true, so `flask db upgrade`
    # and the tests never start a scheduler by accident.
    SCHEDULER_ENABLED = os.getenv("SCHEDULER_ENABLED", "").lower() == "true"

    # Email (verification links). Optional: without BREVO_API_KEY nothing is emailed and the link is
    # printed to the console/log instead, which is what you want while developing. See docs/deployment.md.
    BREVO_API_KEY = os.getenv("BREVO_API_KEY") or None
    MAIL_SENDER_EMAIL = os.getenv("MAIL_SENDER_EMAIL") or None  # must be the sender you verified in Brevo
    MAIL_SENDER_NAME = os.getenv("MAIL_SENDER_NAME") or "FrameRate"
    FRONTEND_URL = (os.getenv("FRONTEND_URL") or "").rstrip("/") or None  # base of the link; default = first CORS origin
    MAIL_TIMEOUT = 8  # seconds to wait for the email service

    # Not environment settings: fixed security switches, a framework switch and a computed path.
    SESSION_COOKIE_HTTPONLY = True  # JavaScript cannot read the login cookie
    SESSION_COOKIE_SAMESITE = "Lax"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # SEC-06: one account per device, sign-up limits, email verification.
    DEVICE_COOKIE_NAME = "fr_device"
    DEVICE_COOKIE_DAYS = 730
    SIGNUP_IP_LIMIT = _int("SIGNUP_IP_LIMIT") or 3  # accounts one network (hashed IP) may create per window; raise it in .env while developing
    SIGNUP_IP_WINDOW_HOURS = 24
    VERIFY_TOKEN_HOURS = 24
    VERIFY_RESEND_SECONDS = 60  # minimum wait between verification emails

    # SEC-07: review-bombing and fake-rating detection.
    DETECTION_INTERVAL_MINUTES = 15
    SUSPICION_WINDOW_HOURS = 24  # the recent ratings that are scored
    SUSPICION_THRESHOLD = 60  # score from 0 to 100 at which ratings are quarantined

    MIGRATIONS_DIR = str(BASE_DIR / "migrations")


class TestingConfig(Config):
    # Tests must not depend on a developer's .env, so they carry their own fixed values.
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "test-secret"
    CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
    TMDB_BASE_URL = "https://api.themoviedb.org/3"
    TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p"
    TMDB_TIMEOUT = 8
    MOVIE_CACHE_DAYS = 7
    WATCH_CACHE_HOURS = 24
    LIST_CACHE_MINUTES = 10
    SESSION_LIFETIME_DAYS = 7
    SESSION_COOKIE_SECURE = False
    SIGNUP_IP_LIMIT = 3  # fixed, so a developer's .env cannot change what the tests expect
    BREVO_API_KEY = None  # the tests must never send a real email, whatever .env says
    MAIL_SENDER_EMAIL = None
    FRONTEND_URL = None
    PROXY_HOPS = 0


# config setting name -> the line it comes from in .env
REQUIRED_SETTINGS = {
    "SECRET_KEY": "SECRET_KEY",
    "SQLALCHEMY_DATABASE_URI": "DATABASE_URL",
    "CORS_ORIGINS": "CORS_ORIGINS",
    "TMDB_BASE_URL": "TMDB_BASE_URL",
    "TMDB_IMAGE_BASE": "TMDB_IMAGE_BASE",
    "TMDB_TIMEOUT": "TMDB_TIMEOUT",
    "MOVIE_CACHE_DAYS": "MOVIE_CACHE_DAYS",
    "WATCH_CACHE_HOURS": "WATCH_CACHE_HOURS",
    "LIST_CACHE_MINUTES": "LIST_CACHE_MINUTES",
    "SESSION_LIFETIME_DAYS": "SESSION_LIFETIME_DAYS",
}


def check_settings(config):
    """Stop the app at startup, with a clear message, if .env is incomplete."""
    missing = [env for key, env in REQUIRED_SETTINGS.items() if config.get(key) in (None, "", [])]
    if missing:
        raise RuntimeError(
            "Missing or invalid settings in .env: " + ", ".join(missing)
            + ". Copy the lines from .env.example and fill them in."
        )