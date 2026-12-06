from sqlalchemy import func

from app.extensions import db
from app.models.movie_stats import MovieStats
from app.models.rating import Rating
from app.services.ranking import bayesian_score


def update_movie_score(movie_id):
    """Recalculate a movie's stats from its active ratings. movie_id is the TMDB id."""
    stats = db.session.query(
        func.count(Rating.id).label("votes"),
        func.avg(Rating.score).label("avg"),
    ).filter(
        Rating.tmdb_id == movie_id,
        Rating.status == "active",
    ).first()

    votes = stats.votes or 0
    avg_rating = float(stats.avg) if stats.avg else 0.0

    new_score = bayesian_score(votes, avg_rating)

    movie_stat = db.session.get(MovieStats, movie_id)
    if not movie_stat:
        movie_stat = MovieStats(movie_id=movie_id)
        db.session.add(movie_stat)

    movie_stat.total_votes = votes
    movie_stat.average_rating = round(avg_rating, 2)
    movie_stat.bayesian_rating = new_score

    db.session.commit()

def rating_distribution(movie_id):
    """How many active ratings each star got, as {"1": n, ..., "5": n}."""
    rows = (
        db.session.query(Rating.score, func.count(Rating.id))
        .filter(Rating.tmdb_id == movie_id, Rating.status == "active")
        .group_by(Rating.score)
        .all()
    )
    counts = {str(star): 0 for star in range(1, 6)}
    for score, count in rows:
        counts[str(score)] = count
    return counts