"""The background job that runs the fake-rating detector (SEC-07).

Started from create_app() only when SCHEDULER_ENABLED=true in .env. Under the Flask debug reloader
the app is created twice; only the child process that serves requests starts the scheduler.
"""
import os

from .suspicion_service import run_detection


def init_scheduler(app):
    if not app.config.get("SCHEDULER_ENABLED") or app.config.get("TESTING"):
        return None
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return None

    from apscheduler.schedulers.background import BackgroundScheduler

    def job():
        with app.app_context():
            try:
                flagged = run_detection()
                if flagged:
                    app.logger.warning("Fake-rating detector quarantined ratings on: %s", flagged)
            except Exception:  # a failed run must not kill the scheduler
                app.logger.exception("Fake-rating detector failed")

    scheduler = BackgroundScheduler(daemon=True)
    scheduler.add_job(
        job, "interval", minutes=app.config["DETECTION_INTERVAL_MINUTES"],
        id="suspicion-detection", max_instances=1, coalesce=True,
    )
    scheduler.start()
    app.extensions["scheduler"] = scheduler
    return scheduler