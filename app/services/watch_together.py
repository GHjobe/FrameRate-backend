from app.extensions import db
from app.models.movie import Movie
from app.models.user import User
from app.models.watchlist import WatchlistItem
from app.services.recommendations import _load_user_ratings, _predict_item_based
from app.services.similarity import user_pearson_similarity


def get_compatibility(user_id, target_user_id):
    all_ratings = _load_user_ratings()
    my_ratings = all_ratings.get(user_id, {})
    their_ratings = all_ratings.get(target_user_id, {})

    shared_ids = [movie_id for movie_id in my_ratings if movie_id in their_ratings]
    shared_count = len(shared_ids)

    if shared_count < 5:
        return {
            "user_id": target_user_id,
            "enough_shared": False,
            "message": "Not enough shared movies",
            "shared_count": shared_count,
            "percentage": None,
        }

    # Shrinkage is already applied inside user_pearson_similarity (default shrinkage=10)
    corr = user_pearson_similarity(my_ratings, their_ratings, min_shared=5, shrinkage=10)
    percentage = round(((corr + 1) / 2) * 100, 1)

    return {
        "user_id": target_user_id,
        "enough_shared": True,
        "message": None,
        "shared_count": shared_count,
        "percentage": percentage,
    }


def get_watch_together_movies(user_ids, strategy="least_misery", limit=10):
    all_ratings = _load_user_ratings()

    # Collect movies already rated by anyone in the group
    seen_ids = set()
    for uid in user_ids:
        seen_ids.update(all_ratings.get(uid, {}).keys())

    # Predict ratings for each member using DATA-06 item-based CF
    preds_by_user = {}
    for uid in user_ids:
        preds_by_user[uid] = _predict_item_based(uid, all_ratings)

    movies = Movie.query.all()
    candidates = []

    for movie in movies:
        if movie.tmdb_id in seen_ids:
            continue

        member_scores = []
        raw_scores = []

        for uid in user_ids:
            user = db.session.get(User, uid)
            # Use predicted score if available, else fallback to user's average or 3.0
            user_r = all_ratings.get(uid, {})
            default_score = sum(user_r.values()) / len(user_r) if user_r else 3.0
            score = round(preds_by_user[uid].get(movie.tmdb_id, default_score), 2)

            raw_scores.append(score)
            member_scores.append({
                "user_id": uid,
                "username": user.username if user else None,
                "predicted_score": score,
            })

        if strategy == "average":
            group_score = round(sum(raw_scores) / len(raw_scores), 2)
        else:
            group_score = round(min(raw_scores), 2)

        candidates.append({
            "tmdb_id": movie.tmdb_id,
            "title": movie.title,
            "year": movie.year,
            "genres": movie.genres or [],
            "poster_path": getattr(movie, "poster_path", None),
            "group_score": group_score,
            "member_scores": member_scores,
        })

    candidates.sort(key=lambda item: item["group_score"], reverse=True)
    return candidates[:limit]


def add_movie_to_group_queue(user_ids, tmdb_id):
    added = []
    for uid in user_ids:
        item = db.session.get(WatchlistItem, (uid, tmdb_id))
        if not item:
            db.session.add(WatchlistItem(user_id=uid, tmdb_id=tmdb_id, status="plan"))
            added.append(uid)
    db.session.commit()
    return added