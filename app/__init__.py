from datetime import timedelta

from flask import Flask
from flask_cors import CORS

from . import models  # noqa: F401  (registers every table with SQLAlchemy and the migrations)
from .blueprints import register_blueprints
from .config import Config, check_settings
from .extensions import db, migrate
from .services.scheduler import init_scheduler
from .utils.errors import register_error_handlers
from .utils.request_logging import init_request_logging


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    if not app.config["TESTING"]:
        check_settings(app.config)

    # How long a login lasts, in days (from .env).
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=app.config["SESSION_LIFETIME_DAYS"])

    # Behind a hosting platform's proxy, trust its X-Forwarded-* headers (and only that many hops).
    if app.config.get("PROXY_HOPS"):
        from werkzeug.middleware.proxy_fix import ProxyFix

        hops = app.config["PROXY_HOPS"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)

    db.init_app(app)
    migrate.init_app(app, db, directory=app.config["MIGRATIONS_DIR"], render_as_batch=True)

    # Only the frontend's origins may call /api, and cookies are allowed (needed for login sessions).
    CORS(
        app,
        resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
        supports_credentials=True,
    )

    register_blueprints(app)

    register_error_handlers(app)  # SEC-02: every error is answered as JSON
    if not app.config["TESTING"]:
        init_request_logging(app)  # SEC-02: method, path, status, time and user id go to logs/requests.log

    init_scheduler(app)  # SEC-07: only when SCHEDULER_ENABLED=true

    return app