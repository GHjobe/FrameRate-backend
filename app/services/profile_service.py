"""Profile, favorites and password change (API-05).

Everything that touches the database for the users routes lives here. blueprints/users.py only
reads the request and builds the response."""
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Movie, Rating, Review, WatchlistItem
from app.models.favorite import Favorite
from app.services.tmdb import get_or_fetch_movie, movie_to_public
from app.utils.security import check_password_policy, hash_password, verify_password


class WrongPasswordError(Exception):
    """The current password given is not the user's password."""


def _day(moment):
    return moment.date().isoformat()


def build_profile(user, private):
    """The profile in the shape the frontend's Profile page reads: joined, favorites, ratings, reviews.
    Only active ratings and visible reviews count. private=True (your own profile) adds the watchlist count."""
    ratings = (
        db.session.query(Rating, Movie)
        .select_from(Rating)
        .join(Movie, Movie.tmdb_id == Rating.tmdb_id)
        .filter(Rating.user_id == user.id, Rating.status == "active")
        .order_by(Rating.updated_at.desc())
        .all()
    )
    reviews = (
        db.session.query(Review, Movie)
        .select_from(Review)
        .join(Rating, Review.rating_id == Rating.id)
        .join(Movie, Movie.tmdb_id == Rating.tmdb_id)
        .filter(Rating.user_id == user.id, Rating.status == "active", Review.is_hidden.is_(False))
        .order_by(Review.created_at.desc())
        .all()
    )
    favorites = (
        db.session.query(Movie)
        .join(Favorite, Favorite.tmdb_id == Movie.tmdb_id)
        .filter(Favorite.user_id == user.id)
        .order_by(Favorite.created_at.desc())
        .all()
    )

    counts = {"ratings": len(ratings), "reviews": len(reviews), "favorites": len(favorites)}
    if private:
        counts["watchlist"] = (
            db.session.query(func.count())
            .select_from(WatchlistItem)
            .filter(WatchlistItem.user_id == user.id)
            .scalar()
        )

    return {
        "username": user.username,
        "joined": _day(user.created_at),
        "counts": counts,
        "favorites": [movie_to_public(m) for m in favorites],
        "ratings": [
            {"movie": movie_to_public(m), "score": r.score, "date": _day(r.updated_at)} for r, m in ratings
        ],
        "reviews": [
            {"movie": movie_to_public(m), "text": rv.body, "date": _day(rv.created_at)} for rv, m in reviews
        ],
    }


def add_favorite(user_id, tmdb_id):
    """Save a favorite. Returns (movie, created). Raises TMDBError if the movie cannot be fetched."""
    movie = get_or_fetch_movie(tmdb_id)
    if db.session.get(Favorite, (user_id, tmdb_id)) is not None:
        return movie, False
    db.session.add(Favorite(user_id=user_id, tmdb_id=tmdb_id))
    try:
        db.session.commit()
    except IntegrityError:  # the same favorite saved twice at the same moment
        db.session.rollback()
        return movie, False
    return movie, True


def remove_favorite(user_id, tmdb_id):
    """Returns False when the movie was not one of the user's favorites."""
    favorite = db.session.get(Favorite, (user_id, tmdb_id))
    if favorite is None:
        return False
    db.session.delete(favorite)
    db.session.commit()
    return True


def new_password_problem(password):
    """A message when the new password is not allowed (Dev 4's policy), otherwise None."""
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    problems = check_password_policy(password)
    return " ".join(problems) if problems else None


def change_password(user, current_password, new_password):
    """Raises WrongPasswordError when the current password is wrong."""
    if not verify_password(current_password, user.password_hash):
        raise WrongPasswordError
    user.password_hash = hash_password(new_password)
    db.session.commit()