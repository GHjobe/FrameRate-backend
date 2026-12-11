"""Run the fake-rating detector once, right now.

    python run_detection.py

The detector normally runs every 15 minutes inside the app (SCHEDULER_ENABLED=true). A free hosting
plan puts the app to sleep when nobody visits, so the schedule cannot be trusted there. Run this on
your own computer, with DATABASE_URL set to the hosted database, to check for fake ratings on demand.
"""
from app import create_app
from app.services.suspicion_service import run_detection


def main():
    app = create_app()
    with app.app_context():
        flagged = run_detection()
    if not flagged:
        print("Nothing suspicious found.")
    for item in flagged:
        print(f"Movie {item['tmdb_id']}: score {item['score']}, {item['quarantined']} rating(s) quarantined (case {item['case_id']})")


if __name__ == "__main__":
    main()
