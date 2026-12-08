"""SEC-07 simulation: inject attacks and legitimate release-night spikes, then run the real detector.

    python simulate_attack.py                 # 25 movies per scenario, seed 1
    python simulate_attack.py --movies 60 --seed 7

It builds a throwaway in-memory database (your real one is never touched), fills it with ordinary
users, ratings and a 30-day history, injects the scenarios below, runs app.services.suspicion_service
.run_detection() exactly as the scheduler would, and reports:

  detection rate      attacked movies the detector flagged
  false positives     movies with NO attack that the detector flagged (organic noise and release nights)
  rating recall       fake ratings that ended up quarantined
  collateral          genuine ratings that were quarantined along with a flagged movie's fakes

Scenarios
  normal              no event, just the usual trickle of ratings
  release_night       LEGITIMATE spike: 60-200 ratings in a day, mostly long-time members rating 4-5
                      stars, a few people who joined that week, some households sharing a network/device
  viral_newcomers     LEGITIMATE but hard: a streamer sends fans, 60% of whom signed up this week
                      (own network, own device each), nearly all rating 4-5 stars
  bomb_naive          1-star bomb from 40-120 accounts under 3 days old, in small farms sharing a
                      network and a device (the common case)
  bomb_small          the same but only 15-25 accounts
  promo_naive         5-star inflation from new accounts sharing networks and devices
  bomb_distributed    new accounts, but each on its own network and device (a more careful attacker)
  bomb_aged           1-star bomb from old, aged accounts on their own networks (bought or hijacked)

The last two are the honest part: the detector leans on account age and shared infrastructure, so an
attacker who avoids both leaves only the spike and the star distribution, which cannot reach the
default threshold on their own. The report shows how much that costs.
"""
import argparse
import random
from datetime import datetime, timedelta, timezone

from app import create_app
from app.config import TestingConfig
from app.extensions import db
from app.models import AccountDevice, Device, Movie, Rating, SignupIp, User
from app.services.suspicion_service import run_detection

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

ORGANIC_SCORES = ([1] * 7 + [2] * 10 + [3] * 23 + [4] * 33 + [5] * 27)  # a typical, slightly positive spread
RELEASE_SCORES = ([1] * 5 + [2] * 7 + [3] * 16 + [4] * 32 + [5] * 40)  # excited fans on release night

SCENARIOS = ["normal", "release_night", "viral_newcomers", "bomb_naive", "bomb_small", "promo_naive", "bomb_distributed", "bomb_aged"]
ATTACKS = {"bomb_naive", "bomb_small", "promo_naive", "bomb_distributed", "bomb_aged"}


class World:
    def __init__(self, rng, app):
        self.rng = rng
        self.counter = 0
        self.veterans = []  # (user_id, network, device_id)
        self.fake_ids = set()  # rating ids that belong to an attack
        self.movie_kind = {}  # tmdb_id -> scenario
        self.event_ratings = {}  # tmdb_id -> rating ids injected for the scenario
        self.app = app

    # -- people -------------------------------------------------------------------------
    def _user(self, age_days):
        self.counter += 1
        user = User(
            username=f"sim{self.counter}", email=f"sim{self.counter}@example.com", password_hash="x",
            created_at=NOW - timedelta(days=age_days), is_sample=True,
        )
        db.session.add(user)
        db.session.flush()
        return user.id

    def _link(self, user_id, network, device_id, shared=False, when=None):
        db.session.add(SignupIp(ip_hash=network, user_id=user_id, created_at=when or NOW - timedelta(days=30)))
        db.session.add(AccountDevice(device_id=device_id, user_id=user_id, shared=shared))

    def _device(self):
        self.counter += 1
        device = Device(device_hash=f"{self.counter:064d}")
        db.session.add(device)
        db.session.flush()
        return device.id

    def build_veterans(self, n=700):
        """Long-time members. About a fifth live in households that share a network, and a third of
        those households also share one device (a family laptop). That is the natural noise the
        detector has to tolerate."""
        rng = self.rng
        made = 0
        while made < n:
            household = rng.choices([1, 2, 3], weights=[80, 14, 6])[0]
            network = f"home-{made}"
            shared_device = self._device() if household > 1 and rng.random() < 0.33 else None
            for k in range(household):
                uid = self._user(rng.randint(40, 700))
                own_device = shared_device if shared_device and k > 0 else self._device()
                self._link(uid, network, own_device, shared=bool(shared_device and k > 0))
                if shared_device and k == 0:
                    pass
                self.veterans.append(uid)
                made += 1
        db.session.commit()

    # -- ratings ------------------------------------------------------------------------
    def _rate(self, user_id, tmdb_id, score, when, fake=False):
        rating = Rating(user_id=user_id, tmdb_id=tmdb_id, score=score, created_at=when)
        db.session.add(rating)
        db.session.flush()
        if fake:
            self.fake_ids.add(rating.id)
        return rating.id

    def baseline(self, tmdb_id, per_day):
        """Ratings over the 30 days before the window, from random veterans."""
        pool = self.rng.sample(self.veterans, min(len(self.veterans), int(per_day * 30 * 1.6) + 20))
        taken = 0
        for day in range(1, 31):
            for _ in range(max(0, int(self.rng.gauss(per_day, per_day ** 0.5)))):
                if taken >= len(pool):
                    break
                when = NOW - timedelta(days=day, hours=self.rng.uniform(0, 23.5))
                if when >= NOW - timedelta(hours=24):
                    continue
                self._rate(pool[taken], tmdb_id, self.rng.choice(ORGANIC_SCORES), when)
                taken += 1
        return pool[taken:]  # veterans who have not rated this movie yet

    def window_times(self, n, hours=24, peak=None):
        rng = self.rng
        if peak is None:
            return [NOW - timedelta(minutes=rng.uniform(1, hours * 60)) for _ in range(n)]
        return [NOW - timedelta(minutes=max(1.0, rng.gauss(peak * 60, 90))) for _ in range(n)]

    def add_movie(self, tmdb_id, kind):
        db.session.add(Movie(tmdb_id=tmdb_id, title=f"{kind} #{tmdb_id}"))
        db.session.flush()
        self.movie_kind[tmdb_id] = kind
        rng = self.rng
        self.event_ratings[tmdb_id] = []

        if kind == "release_night":
            free = self.baseline(tmdb_id, rng.uniform(0.3, 3))
            n = rng.randint(60, 200)
            times = self.window_times(n, peak=rng.uniform(3, 14))
            for i, when in enumerate(times):
                if rng.random() < 0.08:  # fans who signed up this week to rate the film
                    uid = self._user(rng.uniform(0.2, 6))
                    self._link(uid, f"new-{uid}", self._device(), when=when - timedelta(days=1))
                else:
                    uid = free[i % len(free)] if i < len(free) else self._user(rng.randint(40, 600))
                    if i >= len(free):
                        self._link(uid, f"late-{uid}", self._device())
                self.event_ratings[tmdb_id].append(self._rate(uid, tmdb_id, rng.choice(RELEASE_SCORES), when))
            return

        if kind == "viral_newcomers":
            free = self.baseline(tmdb_id, rng.uniform(0.3, 3))
            for i, when in enumerate(self.window_times(rng.randint(60, 150), hours=6)):
                if rng.random() < 0.6:  # a fan who signed up this week
                    age = rng.uniform(0.1, 5)
                    uid = self._user(age)
                    self._link(uid, f"fan-{uid}", self._device(), when=when - timedelta(days=age) + timedelta(minutes=5))
                else:
                    uid = free[i % len(free)] if i < len(free) else self._user(rng.randint(40, 600))
                    if i >= len(free):
                        self._link(uid, f"late-{uid}", self._device())
                self.event_ratings[tmdb_id].append(self._rate(uid, tmdb_id, rng.choice(RELEASE_SCORES), when))
            return

        free = self.baseline(tmdb_id, rng.uniform(2, 8))
        if kind == "normal":
            n = max(0, int(rng.gauss(self._mean_day(tmdb_id), self._mean_day(tmdb_id) ** 0.5)))
            for i, when in enumerate(self.window_times(n)):
                if i < len(free):
                    self.event_ratings[tmdb_id].append(self._rate(free[i], tmdb_id, rng.choice(ORGANIC_SCORES), when))
            return

        # ---- attacks ----
        size = {"bomb_small": rng.randint(15, 25)}.get(kind, rng.randint(40, 120))
        score_pool = {"promo_naive": [5]}.get(kind, [1] * 8 + [2] * 2)
        times = self.window_times(size, hours=4)
        farm_size = rng.randint(4, 8)
        farm_network = farm_device = None
        for i, when in enumerate(times):
            age = rng.uniform(0.1, 2.5) if kind in {"bomb_naive", "bomb_small", "promo_naive"} else (
                rng.uniform(0.1, 3) if kind == "bomb_distributed" else rng.uniform(40, 300))
            uid = self._user(age)
            registered = when - timedelta(days=age) + timedelta(minutes=5)
            if kind in {"bomb_naive", "bomb_small", "promo_naive"}:
                if i % farm_size == 0:  # a new farm: one network, one browser used for all of them
                    farm_network, farm_device = f"farm-{tmdb_id}-{i}", self._device()
                self._link(uid, farm_network, farm_device, shared=i % farm_size != 0, when=registered)
            else:  # careful attacker: own network and own device per account
                self._link(uid, f"vpn-{uid}", self._device(), when=registered)
            self.event_ratings[tmdb_id].append(self._rate(uid, tmdb_id, rng.choice(score_pool), when, fake=True))

    def _mean_day(self, tmdb_id):
        count = Rating.query.filter_by(tmdb_id=tmdb_id).count()
        return max(1.0, count / 30)


def pct(part, whole):
    return f"{100 * part / whole:5.1f}%" if whole else "   n/a"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--movies", type=int, default=25, help="movies per scenario (default 25)")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--threshold", type=int, default=None, help="override SUSPICION_THRESHOLD")
    args = parser.parse_args()

    app = create_app(TestingConfig)  # in-memory database: nothing real is touched
    with app.app_context():
        db.create_all()
        world = World(random.Random(args.seed), app)
        world.build_veterans()

        tmdb_id = 0
        for kind in SCENARIOS:
            for _ in range(args.movies):
                tmdb_id += 1
                world.add_movie(tmdb_id, kind)
            db.session.commit()

        total = Rating.query.count()
        flagged = {f["tmdb_id"]: f for f in run_detection(now=NOW, threshold=args.threshold)}
        statuses = {rid: status for rid, status in db.session.query(Rating.id, Rating.status)}

        print(f"\nSEC-07 simulation: seed {args.seed}, {args.movies} movies per scenario, {total} ratings, "
              f"threshold {args.threshold or app.config['SUSPICION_THRESHOLD']}\n")
        print(f"{'scenario':<18}{'movies flagged':>16}{'mean score':>12}{'fakes quarantined':>20}{'genuine quarantined':>21}")
        print("-" * 87)
        attacked = attacked_hit = legit = legit_hit = 0
        for kind in SCENARIOS:
            ids = [t for t, k in world.movie_kind.items() if k == kind]
            hits = [t for t in ids if t in flagged]
            scores = [flagged[t]["score"] for t in hits]
            event = [r for t in ids for r in world.event_ratings[t]]
            quarantined = [r for r in event if statuses[r] == "quarantined"]
            if kind in ATTACKS:
                attacked += len(ids)
                attacked_hit += len(hits)
                fakes = f"{len(quarantined)}/{len(event)} ({pct(len(quarantined), len(event)).strip()})"
                genuine = "-"
            else:
                legit += len(ids)
                legit_hit += len(hits)
                fakes = "-"
                genuine = f"{len(quarantined)}/{len(event)} ({pct(len(quarantined), len(event)).strip()})"
            mean = f"{sum(scores) / len(scores):.0f}" if scores else "-"
            print(f"{kind:<18}{f'{len(hits)}/{len(ids)} ({pct(len(hits), len(ids)).strip()})':>16}{mean:>12}{fakes:>20}{genuine:>21}")

        print("-" * 87)
        print(f"Detection rate (all attacks):      {attacked_hit}/{attacked}  {pct(attacked_hit, attacked).strip()}")
        print(f"False positives (no-attack movies): {legit_hit}/{legit}  {pct(legit_hit, legit).strip()}")
        naive = [t for t, k in world.movie_kind.items() if k in {"bomb_naive", "bomb_small", "promo_naive"}]
        print(f"Detection rate (naive attacks only): {sum(t in flagged for t in naive)}/{len(naive)}  "
              f"{pct(sum(t in flagged for t in naive), len(naive)).strip()}")
        fakes_all = world.fake_ids
        print(f"Fake ratings quarantined overall:   {sum(statuses[r] == 'quarantined' for r in fakes_all)}/{len(fakes_all)}")
        print()


if __name__ == "__main__":
    main()