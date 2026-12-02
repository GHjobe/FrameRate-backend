from app.services.similarity import (
    adjusted_cosine_similarity,
    mean_center,
    user_pearson_similarity,
)


def test_mean_center():
    centered = mean_center({10: 5.0, 20: 3.0, 30: 4.0})
    assert centered[10] == 1.0
    assert centered[20] == -1.0
    assert centered[30] == 0.0


def test_below_min_shared_returns_zero():
    item_a = {1: 1.0, 2: -1.0}
    item_b = {1: 1.0, 2: -1.0}
    assert adjusted_cosine_similarity(item_a, item_b, min_shared=3) == 0.0


def test_shrinkage_penalizes_small_overlap():
    small_a = {1: 1.0, 2: -1.0, 3: 0.5}
    small_b = {1: 1.0, 2: -1.0, 3: 0.5}

    large_a = {i: (1.0 if i % 2 == 0 else -1.0) for i in range(1, 21)}
    large_b = {i: (1.0 if i % 2 == 0 else -1.0) for i in range(1, 21)}

    sim_small = adjusted_cosine_similarity(small_a, small_b, min_shared=3, shrinkage=10)
    sim_large = adjusted_cosine_similarity(large_a, large_b, min_shared=3, shrinkage=10)

    assert 0 < sim_small < sim_large < 1.0


def test_opposite_tastes_give_negative_similarity():
    item_a = {1: 1.0, 2: -1.0, 3: 1.0}
    item_b = {1: -1.0, 2: 1.0, 3: -1.0}
    assert adjusted_cosine_similarity(item_a, item_b, min_shared=3) < 0


def test_user_pearson_similarity():
    user_1 = {101: 5.0, 102: 4.0, 103: 1.0}
    user_2 = {101: 4.5, 102: 3.5, 103: 1.5}
    sim = user_pearson_similarity(user_1, user_2, min_shared=3, shrinkage=10)
    assert sim > 0