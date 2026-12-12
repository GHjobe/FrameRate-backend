import random
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models.movie import Movie
from app.models.preferences import UserPreferences
from app.models.rating import Rating
from app.models.review import Review
from app.models.user import User

SAMPLE_MOVIES = [
    (27205, "Inception", 2010, ["Sci-Fi", "Action", "Thriller"]),
    (157336, "Interstellar", 2014, ["Sci-Fi", "Drama"]),
    (603, "The Matrix", 1999, ["Sci-Fi", "Action"]),
    (335984, "Blade Runner 2049", 2017, ["Sci-Fi", "Drama"]),
    (329865, "Arrival", 2016, ["Sci-Fi", "Drama"]),
    (155, "The Dark Knight", 2008, ["Action", "Crime", "Drama"]),
    (76341, "Mad Max: Fury Road", 2015, ["Action", "Sci-Fi"]),
    (245891, "John Wick", 2014, ["Action", "Thriller"]),
    (496243, "Parasite", 2019, ["Thriller", "Drama", "Comedy"]),
    (278, "The Shawshank Redemption", 1994, ["Drama", "Crime"]),
    (238, "The Godfather", 1972, ["Drama", "Crime"]),
    (244786, "Whiplash", 2014, ["Drama", "Music"]),
    (313369, "La La Land", 2016, ["Drama", "Romance", "Music"]),
    (120467, "The Grand Budapest Hotel", 2014, ["Comedy", "Drama"]),
    (8363, "Superbad", 2007, ["Comedy"]),
    (546554, "Knives Out", 2019, ["Comedy", "Mystery", "Crime"]),
    (419430, "Get Out", 2017, ["Horror", "Thriller", "Mystery"]),
    (493922, "Hereditary", 2018, ["Horror", "Drama"]),
    (694, "The Shining", 1980, ["Horror", "Thriller"]),
    (129, "Spirited Away", 2001, ["Animation", "Fantasy"]),
    (324857, "Spider-Man: Into the Spider-Verse", 2018, ["Animation", "Action", "Sci-Fi"]),
    (4935, "Howl's Moving Castle", 2004, ["Animation", "Fantasy", "Romance"]),
    (372058, "Your Name.", 2016, ["Animation", "Romance", "Drama"]),
    (550, "Fight Club", 1999, ["Drama", "Thriller"]),
    (680, "Pulp Fiction", 1994, ["Crime", "Thriller"]),
]

TASTE_PROFILES = [
    ("scifi", ["Sci-Fi", "Action"]),
    ("drama", ["Drama", "Crime"]),
    ("comedy", ["Comedy", "Mystery"]),
    ("horror", ["Horror", "Thriller"]),
    ("anime", ["Animation", "Fantasy", "Romance"]),
]

POSITIVE_REVIEWS = [
    "Really enjoyed this one from start to finish.",
    "Great pacing and solid performances all around.",
    "One of my favorites in this genre, easy rewatch.",
    "Loved the direction and cinematography here.",
]

MIXED_REVIEWS = [
    "Decent watch, had a few slow parts though.",
    "Not bad overall, worth seeing at least once.",
    "Good concept, execution was a bit uneven.",
]

NEGATIVE_REVIEWS = [
    "Not really my kind of movie.",
    "Couldn't get into the story, felt too long.",
    "Expected more based on the hype.",
]


def seed_movies():
    for tmdb_id, title, year, genres in SAMPLE_MOVIES:
        movie = db.session.get(Movie, tmdb_id)
        if movie is None:
            movie = Movie(tmdb_id=tmdb_id, title=title, year=year, genres=genres)
            db.session.add(movie)
        else:
            movie.title = title
            movie.year = year
            movie.genres = genres
    db.session.flush()


def seed_users(count=40):
    # clear old sample accounts so the script can be re-run safely
    # (only this script's own accounts: seed_community.py and seed_demo.py have theirs)
    old_samples = User.query.filter_by(is_sample=True).filter(User.email.like("%@framerate.local")).all()
    for u in old_samples:
        db.session.delete(u)
    db.session.flush()

    rng = random.Random(42)
    pw_hash = generate_password_hash("SamplePass123!")
    now = datetime.now(timezone.utc)

    for i in range(1, count + 1):
        profile_name, fav_genres = TASTE_PROFILES[(i - 1) % len(TASTE_PROFILES)]
        user = User(
            username=f"sample_{profile_name}_{i:02d}",
            email=f"sample_{i:02d}@framerate.local",
            password_hash=pw_hash,
            email_verified=True,
            onboarding_completed=True,
            is_sample=True,
            created_at=now - timedelta(days=rng.randint(60, 180)),
        )
        db.session.add(user)
        db.session.flush()

        prefs = UserPreferences(user_id=user.id, genres=fav_genres, services=["netflix"])
        db.session.add(prefs)

        picked = rng.sample(SAMPLE_MOVIES, rng.randint(10, 18))
        for tmdb_id, _, _, movie_genres in picked:
            matches_taste = any(g in fav_genres for g in movie_genres)
            if matches_taste:
                score = rng.choices([3, 4, 5], weights=[1, 3, 5])[0]
            else:
                score = rng.choices([1, 2, 3, 4], weights=[2, 3, 3, 1])[0]

            rated_at = now - timedelta(days=rng.randint(1, 59))
            rating = Rating(
                user_id=user.id,
                tmdb_id=tmdb_id,
                score=score,
                status="active",
                created_at=rated_at,
                updated_at=rated_at,
            )
            db.session.add(rating)
            db.session.flush()

            if rng.random() < 0.4:
                if score >= 4:
                    body = rng.choice(POSITIVE_REVIEWS)
                elif score == 3:
                    body = rng.choice(MIXED_REVIEWS)
                else:
                    body = rng.choice(NEGATIVE_REVIEWS)

                review = Review(
                    rating_id=rating.id,
                    body=body,
                    created_at=rated_at,
                )
                db.session.add(review)

    db.session.commit()


def main():
    app = create_app()
    with app.app_context():
        seed_movies()
        seed_users(40)
        print("Seeded 25 movies and 40 sample users.")


if __name__ == "__main__":
    main()