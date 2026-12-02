from app.services.wilson import wilson_lower_bound


def test_zero_votes():
    assert wilson_lower_bound(0, 0) == 0.0


def test_ninety_of_hundred_beats_three_of_three():
    score_small = wilson_lower_bound(3, 3)
    score_large = wilson_lower_bound(90, 100)
    assert score_large > score_small


def test_all_not_helpful():
    assert wilson_lower_bound(0, 10) == 0.0


def test_more_helpful_votes_scores_higher():
    assert wilson_lower_bound(8, 10) > wilson_lower_bound(2, 10)