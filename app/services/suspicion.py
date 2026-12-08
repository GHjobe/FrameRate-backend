"""Review-bombing and fake-rating scoring (SEC-07). Pure functions: no database, no clock, no Flask.

A movie's recent ratings (the "window", normally the last 24 hours) are scored from 0 to 100
from four signals. Each signal is turned into a number from 0 to 1 and multiplied by its weight:

  spike       25  how far the window's rating count is above the movie's own 30-day daily average,
                  as a z-score. 0 points at z <= 1, full points at z >= 6.
  extreme     20  the share of the window's ratings that are 1 or 5 stars. A normal movie has about
                  a third; 0 points at 40% or below, full points at 100%.
  new         25  the share of the window's ratings from accounts less than 7 days old at the time.
                  0 points at 10% or below, full points at 60%.
  linked      30  the share of the window's raters who share a device or a network with another
                  rater in the window. Sharing a device counts fully, sharing only a network counts
                  half (dorms and families share networks). 0 points at none, full points at 50%.

The score is only non-zero when there IS a spike (z above SPIKE_Z) and at least MIN_RATINGS ratings
in the window. A steady trickle of new accounts is normal for a growing site, and three ratings
cannot be an attack. A release-night rush by long-time members scores low because only the spike
and maybe the extreme share fire; an attack also trips the account-age and shared-infrastructure
signals, which is what separates the two.

Known blind spot: a slow drip of bad ratings over weeks never makes a spike.
"""
import math
from dataclasses import dataclass, field

SPIKE_Z = 3.0
MIN_RATINGS = 10
NEW_ACCOUNT_DAYS = 7

WEIGHTS = {"spike": 25, "extreme": 20, "new": 25, "linked": 30}
# (value where the signal starts to count, value where it is at full strength)
RAMPS = {"spike": (1.0, 6.0), "extreme": (0.4, 1.0), "new": (0.1, 0.6), "linked": (0.0, 0.5)}


@dataclass(frozen=True)
class RatingObs:
    """One recent rating, with what the detector needs to know about the person who gave it."""

    rating_id: int
    user_id: int
    score: int
    account_age_days: float  # age of the account when it gave the rating
    device_ids: frozenset = field(default_factory=frozenset)
    network_ids: frozenset = field(default_factory=frozenset)  # hashed sign-up networks


@dataclass(frozen=True)
class SuspicionResult:
    score: int  # 0 to 100
    z: float
    signals: dict  # name -> {"value": raw measurement, "points": what it added to the score}
    flagged_rating_ids: tuple  # the ratings that carry a personal risk flag (new or linked account)
    window_count: int


def clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def ramp(value, start, full):
    """0 at or below start, 1 at or above full, a straight line in between."""
    return clamp((value - start) / (full - start))


def spike_z(baseline_daily_counts, window_count):
    """How unusual window_count is next to the movie's usual number of ratings per day.

    baseline_daily_counts is the daily rating count for each of the previous ~30 days (zeros
    included). The spread is never allowed to be smaller than what random counting alone produces
    (the square root of the mean) or 1, so a movie that gets one rating a month does not turn
    every new rating into a huge z-score.
    """
    days = len(baseline_daily_counts)
    if days == 0:
        mean, spread = 0.0, 1.0
    else:
        mean = sum(baseline_daily_counts) / days
        variance = sum((c - mean) ** 2 for c in baseline_daily_counts) / days
        spread = max(math.sqrt(variance), math.sqrt(mean), 1.0)
    return (window_count - mean) / spread


def extreme_share(scores):
    return sum(1 for s in scores if s in (1, 5)) / len(scores) if scores else 0.0


def new_account_share(observations, days=NEW_ACCOUNT_DAYS):
    if not observations:
        return 0.0
    return sum(1 for o in observations if o.account_age_days < days) / len(observations)


def linked_users(observations):
    """Split the raters into (users sharing a device with another rater, users sharing only a network)."""
    by_device, by_network = {}, {}
    for o in observations:
        for d in o.device_ids:
            by_device.setdefault(d, set()).add(o.user_id)
        for n in o.network_ids:
            by_network.setdefault(n, set()).add(o.user_id)
    on_device = {u for users in by_device.values() if len(users) > 1 for u in users}
    on_network = {u for users in by_network.values() if len(users) > 1 for u in users}
    return on_device, on_network - on_device


def linked_share(observations):
    """Share of raters in a shared-device or shared-network group; a device link counts double a network link."""
    users = {o.user_id for o in observations}
    if not users:
        return 0.0
    on_device, network_only = linked_users(observations)
    return (len(on_device & users) + 0.5 * len(network_only & users)) / len(users)


def score_movie(observations, baseline_daily_counts):
    """Score one movie's recent ratings. See the module docstring for the signals."""
    count = len(observations)
    z = spike_z(baseline_daily_counts, count)

    on_device, network_only = linked_users(observations)
    values = {
        "spike": z,
        "extreme": extreme_share([o.score for o in observations]),
        "new": new_account_share(observations),
        "linked": linked_share(observations),
    }
    scored = count >= MIN_RATINGS and z > SPIKE_Z
    signals = {}
    total = 0.0
    for name, value in values.items():
        points = WEIGHTS[name] * ramp(value, *RAMPS[name]) if scored else 0.0
        total += points
        signals[name] = {"value": round(value, 3), "points": round(points, 1)}

    flagged = tuple(
        o.rating_id
        for o in observations
        if o.account_age_days < NEW_ACCOUNT_DAYS or o.user_id in on_device or o.user_id in network_only
    )
    return SuspicionResult(
        score=int(round(total)),
        z=round(z, 2),
        signals=signals,
        flagged_rating_ids=flagged if scored else (),
        window_count=count,
    )