"""Fill a database with everything a demo needs. Safe to run again.

    python seed_demo.py

It works on the database in .env (DATABASE_URL). To fill a hosted database, run it on your own
computer with DATABASE_URL set to the host's *external* database address.

What you get
  * 25 movies and 40 sample users with ratings (from seed_data.py), and the movie details and posters
    from TMDB when a TMDB token is set.
  * Demo accounts (all with the password printed at the end):
      demo_user      a normal member who finished onboarding, with ratings and reviews
      demo_friend    similar taste to demo_user, so Watch Together shows a compatibility score
      demo_mod       a moderator
      demo_new       a brand-new, unverified account, to show onboarding and the verify-email banner
  * A fake-rating attack on one movie (30 new accounts giving 1 star), already caught by the detector,
    so the Moderation > Suspicion Dashboard has a case to review.
  * A report on a review, for Moderation > Reports Queue.
  * A device that blocked a second sign-up, for Moderation > Shared Devices.

Run it again before the demo to put the Moderation tabs back to their starting state.
For hundreds of users who rate, review and vote on reviews, run seed_community.py afterwards.
"""
import hashlib
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    AccountDevice,
    Device,
    Movie,
    Rating,
    Report,
    Review,
    SignupIp,
    SuspicionCase,
    User,
    UserPreferences,
)
from app.services.stats_service import update_movie_score
from app.services.suspicion_service import run_detection
from seed_data import SAMPLE_MOVIES, seed_movies, seed_users

DEMO_PASSWORD = "DemoPass123!"
ATTACKED_MOVIE = 329865  # Arrival
BOT_COUNT = 30

DEMO_REVIEWS = {
    "demo_user": [
        (27205, 5, "The layered dreams still hold up. I noticed something new on this rewatch."),
        (278, 5, "A perfect story about hope. Nothing else comes close."),
        (496243, 4, "Funny, tense and then devastating. The way it changes tone is brilliant."),
    ],
}

# What each demo account rates: {movie id: stars}. demo_friend shares 8 movies with demo_user and
# agrees mostly (so the compatibility score is high but not 100%); each also rated a few the other did not.
DEMO_RATINGS = {
    "demo_user": {27205: 5, 157336: 5, 603: 4, 335984: 4, 155: 5, 278: 5, 496243: 4, 245891: 3, 238: 5, 76341: 3},
    "demo_friend": {27205: 4, 157336: 5, 603: 4, 335984: 3, 155: 5, 278: 5, 496243: 5, 245891: 2, 329865: 4},
}


def now():
    return datetime.now(timezone.utc)


def ensure_user(username, role="user", verified=True, onboarded=True, age_days=60, genres=None):
    """Create the account (or reset it to a known state). Returns the User."""
    user = User.query.filter(func.lower(User.username) == username.lower()).first()
    if user is None:
        user = User(username=username, email=f"{username}@demo.framerate.local", password_hash="x")
        db.session.add(user)
    user.password_hash = generate_password_hash(DEMO_PASSWORD)
    user.role = role
    user.email_verified = verified
    user.onboarding_completed = onboarded
    user.is_suspended = False
    user.created_at = now() - timedelta(days=age_days)
    db.session.flush()
    if onboarded and genres is not None:
        prefs = UserPreferences.query.filter_by(user_id=user.id).first() or UserPreferences(user_id=user.id)
        prefs.genres = genres
        prefs.services = ["Netflix"]
        db.session.add(prefs)
    return user


def reset_ratings(user, ratings, reviews=()):
    Rating.query.filter_by(user_id=user.id).delete()
    db.session.flush()
    when = now() - timedelta(days=5)
    made = {}
    for i, (tmdb_id, stars) in enumerate(ratings.items()):
        rating = Rating(user_id=user.id, tmdb_id=tmdb_id, score=stars, status="active", created_at=when - timedelta(days=i))
        db.session.add(rating)
        db.session.flush()
        made[tmdb_id] = rating
    for tmdb_id, _stars, body in reviews:
        db.session.add(Review(rating_id=made[tmdb_id].id, body=body))


def warm_movie_details():
    """Fetch posters and details from TMDB so lists show pictures. Skipped quietly if TMDB is unreachable."""
    from app.services.tmdb import get_or_fetch_movie

    fetched = 0
    for tmdb_id, *_ in SAMPLE_MOVIES:
        try:
            get_or_fetch_movie(tmdb_id)
            fetched += 1
        except Exception:
            pass
    return fetched


def plant_attack():
    """30 brand-new accounts, in small groups on the same network, all giving one star. Then run the detector."""
    SuspicionCase.query.filter_by(tmdb_id=ATTACKED_MOVIE).delete()
    for bot in User.query.filter(User.username.like("bot\\_%", escape="\\")).all():
        db.session.delete(bot)  # their ratings and network records go with them
    db.session.flush()

    created = now() - timedelta(hours=3)
    for i in range(BOT_COUNT):
        bot = User(
            username=f"bot_{i:02d}", email=f"bot_{i:02d}@demo.framerate.local", password_hash="x",
            email_verified=True, is_sample=True, created_at=created,
        )
        db.session.add(bot)
        db.session.flush()
        db.session.add(SignupIp(ip_hash=hashlib.sha256(f"demo-net-{i // 5}".encode()).hexdigest(), user_id=bot.id, created_at=created))
        db.session.add(Rating(user_id=bot.id, tmdb_id=ATTACKED_MOVIE, score=1, status="active",
                              created_at=now() - timedelta(minutes=10 + 4 * i)))
    db.session.commit()
    update_movie_score(ATTACKED_MOVIE)
    return run_detection()


def plant_report(reporter):
    """demo_friend reports a review written by one of the sample users."""
    Report.query.filter_by(reporter_id=reporter.id).delete()
    review = (
        Review.query.join(Rating, Rating.id == Review.rating_id)
        .join(User, User.id == Rating.user_id)
        .filter(User.is_sample.is_(True), Review.is_hidden.is_(False))
        .order_by(Review.id)
        .first()
    )
    if review is None:
        return None
    db.session.add(Report(review_id=review.id, reporter_id=reporter.id, reason="spam",
                          details="Looks copy-pasted and has nothing to do with the movie."))
    return review


def plant_blocked_device(owner):
    """A device whose owner already has an account, and that blocked two more sign-ups."""
    digest = hashlib.sha256(b"demo-shared-laptop").hexdigest()
    device = Device.query.filter_by(device_hash=digest).first() or Device(device_hash=digest)
    device.blocked_attempts = 2
    device.last_blocked_at = now() - timedelta(hours=1)
    db.session.add(device)
    db.session.flush()
    if not AccountDevice.query.filter_by(device_id=device.id, user_id=owner.id).first():
        db.session.add(AccountDevice(device_id=device.id, user_id=owner.id, shared=False))
    if device.exception is not None:
        db.session.delete(device.exception)


def main():
    app = create_app()
    with app.app_context():
        random.seed(7)
        if User.query.filter_by(is_sample=True).filter(~User.username.like("bot\\_%", escape="\\")).count() == 0:
            seed_movies()
            seed_users(40)
            db.session.commit()
            print("Seeded 25 movies and 40 sample users.")
        else:
            seed_movies()
            db.session.commit()

        fetched = warm_movie_details()
        print(f"Movie details from TMDB: {fetched}/{len(SAMPLE_MOVIES)}" + ("" if fetched else "  (TMDB not reachable or no token: posters will be empty)"))

        user = ensure_user("demo_user", genres=["Sci-Fi", "Drama"])
        friend = ensure_user("demo_friend", genres=["Drama", "Crime"])
        ensure_user("demo_mod", role="moderator", genres=["Action"])
        ensure_user("demo_new", verified=False, onboarded=False, age_days=0)
        reset_ratings(user, DEMO_RATINGS["demo_user"], DEMO_REVIEWS["demo_user"])
        reset_ratings(friend, DEMO_RATINGS["demo_friend"])
        db.session.commit()
        for tmdb_id in {m for r in DEMO_RATINGS.values() for m in r}:
            update_movie_score(tmdb_id)

        flagged = plant_attack()
        print(f"Fake-rating detector: {len(flagged)} movie(s) flagged" + (f", score {flagged[0]['score']}" if flagged else " (unexpected: nothing flagged)"))

        review = plant_report(friend)
        plant_blocked_device(user)
        db.session.commit()
        print("Report planted." if review else "No sample review found to report.")

        print("\nDemo accounts (password for all: " + DEMO_PASSWORD + ")")
        for name, note in [("demo_user", "member with ratings and reviews"), ("demo_friend", "similar taste, for Watch Together"),
                           ("demo_mod", "moderator"), ("demo_new", "new and unverified: onboarding + verify banner")]:
            print(f"  {name:<12} {note}")
        title = db.session.get(Movie, ATTACKED_MOVIE).title
        print(f"\nModeration has: 1 open report, 1 flagged movie ({title}), 1 blocked device.")


if __name__ == "__main__":
    main()
