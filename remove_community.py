"""Remove the sample community made by seed_community.py.

    python remove_community.py            # shows what would go and asks you to type yes
    python remove_community.py --dry-run  # only shows the numbers, deletes nothing
    python remove_community.py --yes      # no question (for scripts)

Only accounts that are BOTH marked is_sample AND have an email ending in @sample.framerate.local are
removed, together with everything they made (ratings, reviews, helpful votes, watchlists, favorites,
preferences). Real accounts, the demo_* accounts, the bot_* accounts from simulate_attack.py and the 40
older users from seed_data.py are never touched. Afterwards every movie that had one of their ratings
gets its score recalculated, so the Bayesian numbers are honest again.

It uses DATABASE_URL from .env (or the environment), like every other script: to clean the hosted
database, set DATABASE_URL to the Render External Database URL first (see docs/deployment.md).
"""
import argparse

from app import create_app
from app.extensions import db
from app.models import Rating, Review, ReviewVote, User
from app.services.stats_service import update_movie_score

DOMAIN = "sample.framerate.local"  # must match seed_community.py


def sample_users():
    return User.query.filter(User.is_sample.is_(True), User.email.like(f"%@{DOMAIN}"))


def count_community():
    ids = [row[0] for row in sample_users().with_entities(User.id)]
    if not ids:
        return {"users": 0, "ratings": 0, "reviews": 0, "votes": 0, "movies": 0}
    return {
        "users": len(ids),
        "ratings": Rating.query.filter(Rating.user_id.in_(ids)).count(),
        "reviews": Review.query.join(Rating, Rating.id == Review.rating_id).filter(Rating.user_id.in_(ids)).count(),
        "votes": ReviewVote.query.filter(ReviewVote.user_id.in_(ids)).count(),
        "movies": db.session.query(Rating.tmdb_id).filter(Rating.user_id.in_(ids)).distinct().count(),
    }


def remove(say=print):
    """Delete the sample community and recompute the affected movies. Returns what was counted."""
    found = count_community()
    if not found["users"]:
        say("No sample community found. Nothing to remove.")
        return found
    ids = [row[0] for row in sample_users().with_entities(User.id)]
    movie_ids = [row[0] for row in db.session.query(Rating.tmdb_id).filter(Rating.user_id.in_(ids)).distinct()]
    sample_users().delete(synchronize_session=False)  # ratings, reviews, votes, ... go with them (cascade)
    db.session.commit()
    for movie_id in movie_ids:
        update_movie_score(movie_id)
    say(f"Removed {found['users']} sample users with {found['ratings']} ratings, {found['reviews']} reviews "
        f"and {found['votes']} helpful votes. Recalculated {len(movie_ids)} movies.")
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    parser.add_argument("--dry-run", action="store_true", help="only show what would be removed")
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        found = count_community()
        print(f"Database: {app.config['SQLALCHEMY_DATABASE_URI'].split('@')[-1]}")
        print(f"Sample community: {found['users']} users, {found['ratings']} ratings, "
              f"{found['reviews']} reviews, {found['votes']} helpful votes, on {found['movies']} movies.")
        if not found["users"] or args.dry_run:
            return
        if not args.yes and input("Type yes to remove them: ").strip().lower() != "yes":
            print("Cancelled. Nothing was changed.")
            return
        remove()


if __name__ == "__main__":
    main()
