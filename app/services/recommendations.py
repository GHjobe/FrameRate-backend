"""Collaborative filtering recommendations. Owner: Dev 6 (DATA-06)."""
from collections import defaultdict

from app.extensions import db
from app.models.movie import Movie
from app.models.preferences import UserPreferences
from app.models.rating import Rating
from app.services.similarity import (
    adjusted_cosine_similarity,
    mean_center,
    user_pearson_similarity,
)


def _load_user_ratings():
    """Return {user_id: {tmdb_id: score}} for all active ratings."""
    rows = Rating.query.filter_by(status="active").all()
    user_ratings = defaultdict(dict)
    for r in rows:
        user_ratings[r.user_id][r.tmdb_id] = float(r.score)
    return user_ratings


def _predict_item_based(user_id, user_ratings, min_shared=3, shrinkage=10):
    my_ratings = user_ratings.get(user_id, {})
    if not my_ratings:
        return {}

    my_avg = sum(my_ratings.values()) / len(my_ratings)
    my_centered = mean_center(my_ratings)

    # Build item vectors: {tmdb_id: {user_id: centered_score}}
    item_vectors = defaultdict(dict)
    for uid, ratings in user_ratings.items():
        centered = mean_center(ratings)
        for tmdb_id, c_score in centered.items():
            item_vectors[tmdb_id][uid] = c_score

    predictions = {}
    for candidate_id, cand_vec in item_vectors.items():
        if candidate_id in my_ratings:
            continue

        weighted_sum = 0.0
        sim_sum = 0.0

        for rated_id, my_c_score in my_centered.items():
            rated_vec = item_vectors.get(rated_id, {})
            sim = adjusted_cosine_similarity(
                cand_vec, rated_vec, min_shared=min_shared, shrinkage=shrinkage
            )
            if sim > 0:
                weighted_sum += sim * my_c_score
                sim_sum += sim

        if sim_sum > 0:
            pred = my_avg + (weighted_sum / sim_sum)
            predictions[candidate_id] = max(1.0, min(5.0, pred))

    return predictions


def _predict_user_based(user_id, user_ratings, min_shared=3, shrinkage=10):
    my_ratings = user_ratings.get(user_id, {})
    if not my_ratings:
        return {}

    my_avg = sum(my_ratings.values()) / len(my_ratings)

    # Find similar users
    neighbors = []
    for other_id, other_ratings in user_ratings.items():
        if other_id == user_id:
            continue
        sim = user_pearson_similarity(
            my_ratings, other_ratings, min_shared=min_shared, shrinkage=shrinkage
        )
        if sim > 0:
            other_avg = sum(other_ratings.values()) / len(other_ratings)
            neighbors.append((sim, other_avg, other_ratings))

    if not neighbors:
        return {}

    # Collect candidate movies rated by neighbors
    candidate_ids = set()
    for _, _, other_ratings in neighbors:
        for tmdb_id in other_ratings:
            if tmdb_id not in my_ratings:
                candidate_ids.add(tmdb_id)

    predictions = {}
    for candidate_id in candidate_ids:
        weighted_sum = 0.0
        sim_sum = 0.0

        for sim, other_avg, other_ratings in neighbors:
            if candidate_id in other_ratings:
                weighted_sum += sim * (other_ratings[candidate_id] - other_avg)
                sim_sum += sim

        if sim_sum > 0:
            pred = my_avg + (weighted_sum / sim_sum)
            predictions[candidate_id] = max(1.0, min(5.0, pred))

    return predictions


# Genre preferences (from Onboarding or the Profile page) nudge the ranking: each genre a movie shares
# with the user's favourites adds GENRE_BOOST to its ranking score, up to GENRE_BOOST_MAX. The nudge is
# small (a rating is 1 to 5), so it settles ties and close calls but cannot lift a movie people with
# your taste disliked. The predicted_score shown to the user is never changed by it.
GENRE_BOOST = 0.25
GENRE_BOOST_MAX = 0.5


def _favourite_genres(user_id):
    prefs = UserPreferences.query.filter_by(user_id=user_id).first()
    return {g.lower(): g for g in (prefs.genres if prefs and prefs.genres else [])}


def _matched_genres(movie, favourites):
    return [g for g in (movie.genres or []) if g.lower() in favourites]


def get_recommendations(user_id, limit=10, method="item"):
    """Return a ranked list of recommended movies for user_id."""
    user_ratings = _load_user_ratings()
    my_ratings = user_ratings.get(user_id, {})
    favourites = _favourite_genres(user_id)

    if method == "user":
        predictions = _predict_user_based(user_id, user_ratings)
    else:
        predictions = _predict_item_based(user_id, user_ratings)

    # Rank by prediction plus the small genre nudge; the best-matching genres win ties.
    candidates = []
    if predictions:
        movies = {m.tmdb_id: m for m in Movie.query.filter(Movie.tmdb_id.in_(list(predictions)))}
        for tmdb_id, pred_score in predictions.items():
            movie = movies.get(tmdb_id)
            if not movie:
                continue
            matched = _matched_genres(movie, favourites)
            boost = min(GENRE_BOOST_MAX, GENRE_BOOST * len(matched))
            candidates.append((pred_score + boost, boost, tmdb_id, pred_score, movie, matched))
    candidates.sort(key=lambda c: (-c[0], -c[1], c[2]))

    results = []
    picked_ids = set(my_ratings.keys())

    for _, _, tmdb_id, pred_score, movie, matched in candidates[:limit]:
        picked_ids.add(tmdb_id)
        results.append({
            "tmdb_id": movie.tmdb_id,
            "title": movie.title,
            "year": movie.year,
            "genres": movie.genres or [],
            "poster_path": getattr(movie, "poster_path", None),
            "predicted_score": round(pred_score, 2),
            "reason": "collaborative",
            "matched_genres": matched,  # which of the user's favourite genres this movie is in
        })

    # Cold-start fallback if we don't have enough collaborative recs yet
    if len(results) < limit:
        prefs = UserPreferences.query.filter_by(user_id=user_id).first()
        fav_genres = set(prefs.genres) if (prefs and prefs.genres) else set()

        # Compute simple average score per movie for fallback ranking
        movie_scores = defaultdict(list)
        for ratings in user_ratings.values():
            for mid, sc in ratings.items():
                movie_scores[mid].append(sc)

        fallback_candidates = []
        for movie in Movie.query.all():
            if movie.tmdb_id in picked_ids:
                continue
            scores = movie_scores.get(movie.tmdb_id, [])
            avg_score = (sum(scores) / len(scores)) if scores else 0.0
            movie_genres = set(movie.genres or [])
            genre_overlap = len(fav_genres & movie_genres)
            reason = "genre_match" if genre_overlap > 0 else "popular"
            fallback_candidates.append((genre_overlap, avg_score, movie, reason))

        fallback_candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)

        for _, avg_score, movie, reason in fallback_candidates:
            if len(results) >= limit:
                break
            results.append({
                "tmdb_id": movie.tmdb_id,
                "title": movie.title,
                "year": movie.year,
                "genres": movie.genres or [],
                "poster_path": getattr(movie, "poster_path", None),
                "predicted_score": round(avg_score, 2) if avg_score > 0 else None,
                "reason": reason,
                "matched_genres": _matched_genres(movie, favourites),
            })

    return results