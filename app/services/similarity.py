import math


def mean_center(ratings_dict):
    if not ratings_dict:
        return {}

    avg = sum(ratings_dict.values()) / len(ratings_dict)
    centered = {}
    for item_id, score in ratings_dict.items():
        centered[item_id] = score - avg
    return centered


def adjusted_cosine_similarity(vec_a, vec_b, min_shared=3, shrinkage=10):
    shared_keys = [k for k in vec_a if k in vec_b]
    n = len(shared_keys)

    if n < min_shared:
        return 0.0

    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0

    for k in shared_keys:
        a = vec_a[k]
        b = vec_b[k]
        dot += a * b
        norm_a += a * a
        norm_b += b * b

    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0

    raw_sim = dot / (math.sqrt(norm_a) * math.sqrt(norm_b))
    # shrink similarity when overlap is small
    return raw_sim * (n / (n + shrinkage))


def user_pearson_similarity(user_a_ratings, user_b_ratings, min_shared=3, shrinkage=10):
    shared_movies = [m for m in user_a_ratings if m in user_b_ratings]
    n = len(shared_movies)

    if n < min_shared:
        return 0.0

    avg_a = sum(user_a_ratings[m] for m in shared_movies) / n
    avg_b = sum(user_b_ratings[m] for m in shared_movies) / n

    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0

    for m in shared_movies:
        da = user_a_ratings[m] - avg_a
        db = user_b_ratings[m] - avg_b
        dot += da * db
        norm_a += da * da
        norm_b += db * db

    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0

    raw_sim = dot / (math.sqrt(norm_a) * math.sqrt(norm_b))
    return raw_sim * (n / (n + shrinkage))