"""Offline evaluation for collaborative filtering. Owner: Dev 6 (DATA-06)."""
import math
import random
from collections import defaultdict

from app import create_app
from app.models.rating import Rating
from app.services.recommendations import _predict_item_based, _predict_user_based


def load_ratings():
    rows = Rating.query.filter_by(status="active").all()
    user_ratings = defaultdict(dict)
    for r in rows:
        user_ratings[r.user_id][r.tmdb_id] = float(r.score)
    return user_ratings


def train_test_split(user_ratings, test_ratio=0.2, seed=42):
    rng = random.Random(seed)
    train = {}
    test = {}

    for uid, ratings in user_ratings.items():
        items = list(ratings.items())
        if len(items) < 5:
            train[uid] = dict(items)
            test[uid] = {}
            continue

        rng.shuffle(items)
        split_idx = max(1, int(len(items) * test_ratio))
        test[uid] = dict(items[:split_idx])
        train[uid] = dict(items[split_idx:])

    return train, test


def evaluate_method(name, predict_fn, train, test, k=5):
    abs_errors = []
    sq_errors = []
    total_test = 0
    covered = 0
    precisions = []

    for uid, test_items in test.items():
        if not test_items:
            continue

        preds = predict_fn(uid, train)
        for tmdb_id, actual in test_items.items():
            total_test += 1
            if tmdb_id in preds:
                covered += 1
                err = preds[tmdb_id] - actual
                abs_errors.append(abs(err))
                sq_errors.append(err * err)

        # Precision@K: among top-K predicted movies, how many were rated >= 4 in test?
        relevant = {mid for mid, score in test_items.items() if score >= 4.0}
        if relevant and preds:
            top_k = [mid for mid, _ in sorted(preds.items(), key=lambda x: x[1], reverse=True)[:k]]
            hits = sum(1 for mid in top_k if mid in relevant)
            precisions.append(hits / k)

    mae = sum(abs_errors) / len(abs_errors) if abs_errors else 0.0
    rmse = math.sqrt(sum(sq_errors) / len(sq_errors)) if sq_errors else 0.0
    coverage = (covered / total_test * 100) if total_test else 0.0
    precision_at_k = (sum(precisions) / len(precisions)) if precisions else 0.0

    print(f"=== {name} ===")
    print(f"  Test ratings : {total_test}")
    print(f"  Covered      : {covered} ({coverage:.1f}%)")
    print(f"  MAE          : {mae:.4f}")
    print(f"  RMSE         : {rmse:.4f}")
    print(f"  Precision@{k}  : {precision_at_k:.4f}")
    print()


def main():
    app = create_app()
    with app.app_context():
        user_ratings = load_ratings()
        if not user_ratings:
            print("No active ratings found. Run `python seed_data.py` first.")
            return

        train, test = train_test_split(user_ratings)
        evaluate_method("Item-Based CF (Adjusted Cosine)", _predict_item_based, train, test)
        evaluate_method("User-Based CF (Pearson)", _predict_user_based, train, test)


if __name__ == "__main__":
    main()