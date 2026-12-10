"""SEC-07: the scoring function (pure), the detection job and the moderator endpoints."""
import random
from datetime import datetime, timedelta, timezone

import pytest

from app.extensions import db
from app.models import (
    AccountDevice,
    AuditLog,
    Device,
    MovieStats,
    Rating,
    SignupIp,
    SuspicionCase,
)
from app.services.suspicion import (
    MIN_RATINGS,
    RatingObs,
    extreme_share,
    linked_share,
    new_account_share,
    score_movie,
    spike_z,
)
from app.services.suspicion_service import run_detection

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
QUIET = [3, 2, 4, 3, 3, 2, 4, 3, 3, 2] * 3  # about 3 ratings a day for 30 days


def obs(i, score=5, age=100.0, devices=(), networks=()):
    return RatingObs(i, i, score, age, frozenset(devices), frozenset(networks))


# ---- the pure scoring function ---------------------------------------------------------

def test_spike_z_compares_the_window_to_the_30_day_average():
    flat = [10] * 30  # no variation at all: the spread falls back to sqrt(mean)
    assert spike_z(flat, 10) == pytest.approx(0.0)
    assert spike_z(flat, 10 + 3 * 10 ** 0.5) == pytest.approx(3.0)
    assert spike_z(QUIET, 3) < 1
    assert spike_z(QUIET, 40) > 10


def test_spike_z_does_not_explode_for_a_movie_with_almost_no_history():
    z = spike_z([0] * 30, 10)  # the spread is floored at 1
    assert z == pytest.approx(10.0)
    assert spike_z([], 10) == pytest.approx(10.0)  # no history at all


def test_extreme_and_new_account_shares():
    assert extreme_share([1, 5, 3, 4]) == 0.5
    assert extreme_share([]) == 0.0
    people = [obs(1, age=0.5), obs(2, age=6.9), obs(3, age=7.0), obs(4, age=300)]
    assert new_account_share(people) == 0.5  # exactly 7 days old is no longer new


def test_linked_share_counts_a_shared_device_double_a_shared_network():
    same_device = [obs(1, devices={"d"}), obs(2, devices={"d"}), obs(3), obs(4)]
    assert linked_share(same_device) == 0.5
    same_network = [obs(1, networks={"n"}), obs(2, networks={"n"}), obs(3), obs(4)]
    assert linked_share(same_network) == 0.25
    both = [obs(1, devices={"d"}, networks={"n"}), obs(2, devices={"d"}, networks={"n"}), obs(3), obs(4)]
    assert linked_share(both) == 0.5  # counted once, as a device link
    assert linked_share([obs(1, devices={"a"}), obs(2, devices={"b"})]) == 0.0
    assert linked_share([]) == 0.0


def test_a_coordinated_attack_scores_very_high():
    attack = [obs(i, score=1, age=0.3, devices={i // 5}, networks={i // 5}) for i in range(40)]
    result = score_movie(attack, QUIET)
    assert result.score >= 90
    assert result.z > 3
    assert len(result.flagged_rating_ids) == 40
    assert set(result.signals) == {"spike", "extreme", "new", "linked"}
    assert sum(s["points"] for s in result.signals.values()) == pytest.approx(result.score, abs=1)


def test_a_release_night_rush_by_long_time_members_scores_low():
    rng = random.Random(7)
    rush = [obs(i, score=rng.choice([5, 5, 4, 4, 3, 1]), age=rng.uniform(30, 500)) for i in range(60)]
    result = score_movie(rush, QUIET)
    assert result.z > 3  # it IS a spike...
    assert result.score < 40  # ...but nothing else about it looks fake
    assert result.flagged_rating_ids == ()


def test_no_spike_means_no_score_even_when_everything_else_looks_bad():
    steady = [obs(i, score=1, age=0.2, devices={0}) for i in range(MIN_RATINGS)]
    result = score_movie(steady, [10] * 30)  # 10 a day is normal for this movie
    assert result.z <= 3
    assert result.score == 0 and result.flagged_rating_ids == ()


def test_too_few_ratings_cannot_be_an_attack():
    few = [obs(i, score=1, age=0.1, devices={0}) for i in range(MIN_RATINGS - 1)]
    assert score_movie(few, [0] * 30).score == 0


def test_an_empty_window_scores_zero():
    result = score_movie([], QUIET)
    assert result.score == 0 and result.window_count == 0


def test_score_is_between_0_and_100():
    worst = [obs(i, score=1, age=0, devices={"d"}, networks={"n"}) for i in range(500)]
    assert score_movie(worst, [0] * 30).score == 100


# ---- the job and the moderator endpoints ------------------------------------------------

def login_as(client, user):
    with client.session_transaction() as session:
        session["user_id"] = user.id


@pytest.fixture()
def world(app, make_user, make_movie):
    """A movie with a quiet 30-day history, ready for an attack or a release rush."""
    make_movie(tmdb_id=1, title="Target")
    veterans = [make_user(created_at=NOW - timedelta(days=400)) for _ in range(60)]
    for day in range(1, 31):  # 2 ratings a day for 30 days
        for k in range(2):
            user = veterans[(day * 2 + k) % len(veterans)]
            if not Rating.query.filter_by(user_id=user.id, tmdb_id=1).first():
                db.session.add(
                    Rating(user_id=user.id, tmdb_id=1, score=random.Random(day + k).choice([3, 4, 4, 5]),
                           created_at=NOW - timedelta(days=day, hours=k + 2))
                )
    db.session.commit()
    return {"veterans": veterans}


def add_attack(make_user, n=25, group=5, device_share=False):
    users = []
    for i in range(n):
        user = make_user(created_at=NOW - timedelta(hours=3))
        db.session.add(SignupIp(ip_hash=f"net-{i // group}", user_id=user.id, created_at=NOW - timedelta(hours=3)))
        if device_share:
            device = Device(device_hash=f"dev-{i // group}".ljust(64, "x")) if i % group == 0 else None
            if device is not None:
                db.session.add(device)
                db.session.flush()
        db.session.add(Rating(user_id=user.id, tmdb_id=1, score=1, created_at=NOW - timedelta(hours=1, minutes=i)))
        users.append(user)
    db.session.commit()
    return users


def test_the_job_quarantines_an_attack_and_opens_a_case(world, make_user):
    baseline = Rating.query.filter_by(tmdb_id=1).count()
    attackers = add_attack(make_user)
    flagged = run_detection(now=NOW)

    assert [f["tmdb_id"] for f in flagged] == [1]
    assert Rating.query.filter_by(tmdb_id=1, status="quarantined").count() == 25
    case = SuspicionCase.query.one()
    assert case.status == "open" and case.score >= 60 and len(case.ratings) == 25
    stats = db.session.get(MovieStats, 1)
    assert stats.total_votes == baseline and stats.average_rating > 3  # the 25 one-star ratings are ignored
    assert {r.user_id for r in Rating.query.filter_by(status="quarantined")} == {u.id for u in attackers}


def test_a_release_night_rush_is_left_alone(world, make_user):
    rng = random.Random(3)
    for i in range(60):
        user = make_user(created_at=NOW - timedelta(days=rng.randint(30, 600)))
        db.session.add(Rating(user_id=user.id, tmdb_id=1, score=rng.choice([5, 5, 5, 4, 4, 3, 1]),
                              created_at=NOW - timedelta(minutes=rng.randint(1, 600))))
    db.session.commit()
    assert run_detection(now=NOW) == []
    assert Rating.query.filter_by(status="quarantined").count() == 0
    assert SuspicionCase.query.count() == 0


def test_only_the_risky_ratings_in_a_flagged_window_are_quarantined(world, make_user):
    add_attack(make_user, n=25)
    real = make_user(created_at=NOW - timedelta(days=200))
    db.session.add(Rating(user_id=real.id, tmdb_id=1, score=5, created_at=NOW - timedelta(minutes=30)))
    db.session.commit()
    run_detection(now=NOW)
    assert Rating.query.filter_by(user_id=real.id).one().status == "active"


def test_running_twice_does_not_open_a_second_case(world, make_user):
    add_attack(make_user)
    run_detection(now=NOW)
    run_detection(now=NOW)
    assert SuspicionCase.query.count() == 1


def test_shared_devices_come_from_sec_06(world, make_user):
    """Accounts that logged in on one browser are linked, even if they signed up on different networks."""
    device = Device(device_hash="z" * 64)
    db.session.add(device)
    db.session.flush()
    for i in range(20):
        user = make_user(created_at=NOW - timedelta(days=1))
        db.session.add(AccountDevice(device_id=device.id, user_id=user.id, shared=i > 0))
        db.session.add(Rating(user_id=user.id, tmdb_id=1, score=1, created_at=NOW - timedelta(minutes=10 + i)))
    db.session.commit()
    result = run_detection(now=NOW)
    assert result and result[0]["score"] >= 60


def test_moderator_lists_and_confirms_a_case(app, client, world, make_user):
    add_attack(make_user)
    run_detection(now=NOW)
    moderator = make_user(role="moderator")
    login_as(client, moderator)

    listing = client.get("/api/mod/suspicion").get_json()["cases"]
    assert len(listing) == 1
    case = listing[0]
    assert case["tmdbId"] == 1 and case["title"] == "Target" and case["status"] == "open"
    assert "year" in case
    assert case["ratingCount"] == 25 and case["score"] >= 60
    assert set(case["signals"]) == {"spike", "extreme", "new", "linked"}
    # the dashboard chart: 14 days, oldest first, with the attack day standing out
    daily = case["daily"]
    assert len(daily) == 14 and daily[-1]["date"] == NOW.date().isoformat()
    assert daily[-1]["count"] >= 25 and max(d["count"] for d in daily[:-1]) <= 3
    # each flagged rating says how old the account was when it rated
    assert all(r["accountAgeDays"] == 0 for r in case["ratings"])

    assert client.post("/api/mod/suspicion/1/decision", json={"decision": "confirm"}).status_code == 400  # note needed
    assert client.post("/api/mod/suspicion/1/decision", json={"decision": "maybe", "note": "x"}).status_code == 400
    done = client.post("/api/mod/suspicion/1/decision", json={"decision": "confirm", "note": "Brigading thread, verified"})
    assert done.status_code == 200 and done.get_json()["status"] == "confirmed"

    assert Rating.query.filter_by(tmdb_id=1, status="removed").count() == 25
    entry = AuditLog.query.one()
    assert (entry.action, entry.target_type, entry.target_id, entry.moderator_id) == ("suspicion_confirm", "movie", 1, moderator.id)
    assert entry.note == "Brigading thread, verified"
    assert client.get("/api/mod/suspicion").get_json()["cases"] == []  # nothing open any more
    assert len(client.get("/api/mod/suspicion?status=confirmed").get_json()["cases"]) == 1
    # a decision needs an open case
    assert client.post("/api/mod/suspicion/1/decision", json={"decision": "confirm", "note": "again"}).status_code == 404


def test_dismissing_restores_the_ratings_and_they_are_not_flagged_again(client, world, make_user):
    baseline = Rating.query.filter_by(tmdb_id=1).count()
    add_attack(make_user)
    run_detection(now=NOW)
    login_as(client, make_user(role="moderator"))
    response = client.post("/api/mod/suspicion/1/decision", json={"decision": "dismiss", "note": "Real fans from a streamer"})
    assert response.status_code == 200
    assert Rating.query.filter_by(tmdb_id=1, status="active").count() == baseline + 25
    assert db.session.get(MovieStats, 1).total_votes == baseline + 25

    assert run_detection(now=NOW) == []  # the moderator's verdict is respected
    assert Rating.query.filter_by(status="quarantined").count() == 0
    assert AuditLog.query.one().action == "suspicion_dismiss"


def test_suspicion_endpoints_are_moderator_only(client, make_user):
    assert client.get("/api/mod/suspicion").status_code == 401
    login_as(client, make_user())
    assert client.get("/api/mod/suspicion").status_code == 403
    assert client.post("/api/mod/suspicion/1/decision", json={"decision": "confirm", "note": "x"}).status_code == 403


def test_the_status_filter_is_validated(client, make_user):
    login_as(client, make_user(role="moderator"))
    assert client.get("/api/mod/suspicion?status=bogus").status_code == 400
