"""Fill the database with a believable community, so every feature has real-looking data to work on.

    python seed_community.py                       # 400 users, a catalog of about 150 movies
    python seed_community.py --users 800 --movies 250
    python seed_community.py --seed 2              # a different random community

What it creates (every account is marked is_sample and uses the address ...@sample.framerate.local):

  * users with different tastes. Each one has favorite genres, one of five hidden "taste clusters",
    a habit of rating generously or harshly, and a level of activity. Most are long-time members; some are
    a few weeks old and a few signed up this week.
  * ratings that follow those tastes. Popular movies get many ratings and obscure ones very few (so the
    Bayesian score has something to correct), and similar people rate similar movies (so the
    recommendation and compatibility features have patterns to find).
  * written reviews (some marked as spoilers), mostly from a minority of enthusiastic reviewers.
  * helpful and not-helpful votes on reviews. Better reviews get more and more positive votes, a few go viral, and
    two are planted on purpose: a review with 3 helpful votes out of 3, and one with 90 out of 100,
    which is the case the Wilson ranking is meant to get right.
  * watchlists, favorites and saved preferences.

The accounts cannot be logged into (no password is set), they are only there to be seen and to be added as friends.
Run it again at any time: the previous sample community is removed first. Your own accounts, the demo
accounts from seed_demo.py and real activity are never touched.

Movies come from the database. If it has fewer than --movies, the missing ones are fetched from TMDB
(that needs the TMDB token in .env). Without TMDB the script uses whatever movies are already there.
To fill a hosted database, run it on your computer with DATABASE_URL set to the host's *external* address.
"""
import argparse
import math
import random
import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func

from app import create_app
from app.extensions import db
from app.models import (
    Favorite,
    Movie,
    MovieStats,
    Rating,
    Review,
    ReviewVote,
    User,
    UserPreferences,
    WatchlistItem,
)
from app.services import discovery
from app.services.tmdb import GENRES
from app.services.stats_service import update_movie_score
from app.services.wilson import wilson_lower_bound

DOMAIN = "sample.framerate.local"
UNUSABLE_PASSWORD = "!sample-account"  # not a valid hash, so nobody can log in to these accounts
MIN_MOVIES = 20  # fewer than this and the data would be too thin to mean anything
CLUSTERS = 5

FIRST = (
    "ana ben carla dino ella fritz gina hugo iris jonas kara leo mia nico olga pablo quinn rosa sam tina "
    "uma vic wes xena yara zane aaron bea cyrus dara eli faye gabe hana ivan jade kai lena marco nina owen "
    "paz rhea sora theo una vera wren yuri zoe andrea basti cherry dante elise felix grace harvey ines jericho "
    "kristine lorenzo maricel nathan paolo regina santi trisha ulysses vanessa waldo ysa zandro angelo bianca "
    "carlo diane enzo faith gio hazel isko joy karl liza migs nelle oscar pia rico sheena tomas".split()
)
LAST = (
    "reyes santos cruz bautista garcia ramos mendoza torres flores castillo rivera villanueva aquino navarro "
    "dizon lim tan sy chua ong yap uy go co lee park kim nguyen silva costa rossi weber novak kowalski".split()
)
ADJ = "midnight quiet lazy velvet neon pixel cosmic mellow grumpy sunny rusty lucky crimson silver paper".split()
NOUN = "cinephile popcorn reel frame critic watcher fox owl wolf panda comet drifter lens sofa marathon".split()

OPENERS = {
    "pos": [
        "{title} completely won me over.", "I went in with low expectations and {title} blew past them.",
        "Easily one of my favorites this year.", "{title} is the kind of movie I keep recommending.",
        "Absolutely loved {title}.", "What a ride. {title} delivers.", "Rewatched {title} and it still holds up.",
    ],
    "mix": [
        "{title} has real strengths and real problems.", "Hard to rate {title}. It is good in places.",
        "Solid but uneven.", "I wanted to love {title} more than I did.", "{title} is fine. Just fine.",
        "Mixed feelings about {title}.",
    ],
    "neg": [
        "I really did not connect with {title}.", "{title} was a letdown for me.", "Sadly {title} did not work for me.",
        "Skip {title} unless you are a completist.", "I do not get the hype around {title}.",
        "{title} had potential and wasted it.",
    ],
}
MIDDLES = {
    "pos": [
        "The performances carry every scene.", "The pacing never drags.", "Beautiful to look at from start to finish.",
        "The score gives it so much feeling.", "The writing is sharp and the dialogue feels natural.",
        "The final act earns every emotion it asks for.", "It balances humor and tension really well.",
        "The cast has great chemistry.", "Every frame looks deliberate.", "It surprised me more than once.",
    ],
    "mix": [
        "The first half is great but the second half loses steam.", "The lead is excellent and the rest are forgettable.",
        "Gorgeous visuals, thin story.", "A few scenes are brilliant, a few are filler.",
        "The ideas are interesting but not fully developed.", "It is a little too long for what it has to say.",
        "The ending is rushed.", "Good idea, uneven execution.",
    ],
    "neg": [
        "The story never found its footing.", "The pacing felt painfully slow.", "I stopped caring about the characters halfway.",
        "The dialogue is stiff and the plot is predictable.", "Great trailer, weak movie.",
        "It is far longer than it needs to be.", "The twists felt forced.", "Nothing here that I have not seen done better.",
    ],
}
GENRE_LINES = {
    "Horror": ["The scares are earned, not cheap.", "The atmosphere had me tense the whole time."],
    "Comedy": ["I actually laughed out loud a few times.", "The jokes land more often than they miss."],
    "Drama": ["It lets quiet moments breathe.", "The emotional beats feel honest."],
    "Sci-Fi": ["The world building is imaginative.", "The concept is strong even where the plot wobbles."],
    "Action": ["The action scenes are clear and well staged.", "The set pieces are the highlight."],
    "Animation": ["The animation is stunning.", "Every frame could be a painting."],
    "Romance": ["The two leads sell the romance.", "It feels sweet without being sappy."],
    "Thriller": ["It keeps you guessing until the end.", "The tension builds nicely."],
    "Crime": ["The crime plot is tightly constructed.", "Morally gray characters done right."],
    "Fantasy": ["The magic feels like part of a real world.", "Rich, imaginative fantasy."],
    "Mystery": ["I did not see the reveal coming.", "The clues are fair, which I appreciate."],
    "Adventure": ["Pure adventure fun.", "The journey is as good as the destination."],
}
CLOSERS = {
    "pos": ["Highly recommend.", "Watch it on the biggest screen you can.", "Easy five stars from me.", "Will watch again."],
    "mix": ["Worth a watch if it sounds like your thing.", "Probably better on a second viewing.", "Rent it, do not buy it."],
    "neg": ["Not for me.", "Your mileage may vary.", "I would not rewatch.", "Wait for streaming."],
}
SPOILER_LINES = [
    "Spoiler: the twist in the third act changes how you see the whole story.",
    "The ending, where everything finally comes together, is the best part (big spoiler).",
    "Without spoiling too much, the final scene made the whole movie for me. Actually, it is a spoiler.",
]
SERVICES = ["Netflix", "Disney+", "Prime Video", "Max", "Apple TV+", "Viu", "iWantTFC"]


def now():
    return datetime.now(timezone.utc)


def clamp(value, low, high):
    return max(low, min(high, value))


# ----------------------------------------------------------------------------------- movies

def load_movie_pool(target, say):
    """Movies for the community to rate, most popular first. Fetches missing ones from TMDB."""
    pool = []
    seen = set()

    def take(items):
        for item in items:
            mid = item["id"]
            if mid not in seen:
                seen.add(mid)
                pool.append(mid)

    if Movie.query.count() < target:
        say(f"Catalog has {Movie.query.count()} movies, fetching up to {target} from TMDB...")
        try:
            page = 1
            while len(seen) < target and page <= 8:  # popular movies first, so rank = popularity
                take(discovery.popular_movies(page)["results"])
                page += 1
            for genre_id in list(GENRES):  # then fill the gaps, one genre at a time
                if len(seen) >= target:
                    break
                for page in (1, 2):
                    take(discovery.discover_movies(genre=genre_id, page=page)["results"])
            db.session.commit()
        except Exception as error:  # TMDB down, no token, ...
            db.session.rollback()
            say(f"  could not reach TMDB ({type(error).__name__}); using the movies already in the database.")

    # everything in the database that is not in the TMDB order above goes after it
    seen_ids = set(pool)
    rest = [m for (m,) in db.session.query(Movie.tmdb_id).order_by(Movie.tmdb_id) if m not in seen_ids]
    pool = [m for m in pool if db.session.get(Movie, m) is not None] + rest
    return pool[: max(target, MIN_MOVIES)] if len(pool) > target else pool


# ----------------------------------------------------------------------------------- people

def make_usernames(rng, count):
    names = set()
    while len(names) < count:
        style = rng.random()
        if style < 0.35:
            name = f"{rng.choice(FIRST)}_{rng.choice(LAST)}"
        elif style < 0.6:
            name = f"{rng.choice(FIRST)}{rng.randint(1, 99)}"
        elif style < 0.85:
            name = f"{rng.choice(ADJ)}{rng.choice(NOUN)}"
        else:
            name = f"{rng.choice(ADJ)}_{rng.choice(NOUN)}{rng.randint(1, 99)}"
        names.add(name[:24])
    return sorted(names)


def make_review_text(rng, title, genres, score, length):
    sentiment = "pos" if score >= 4 else "mix" if score == 3 else "neg"
    sentences = [rng.choice(OPENERS[sentiment])]
    extra = {"short": 0, "medium": rng.randint(1, 2), "long": rng.randint(3, 4)}[length]
    pool = list(MIDDLES[sentiment])
    for genre in genres:
        pool += GENRE_LINES.get(genre, [])
    rng.shuffle(pool)
    sentences += pool[:extra]
    if length != "short":
        sentences.append(rng.choice(CLOSERS[sentiment]))
    return " ".join(sentences).format(title=title)


# ----------------------------------------------------------------------------------- main build

def build(users_wanted, movies_wanted, seed, say):
    rng = random.Random(seed)
    t0 = now()

    # --- 0. clear the previous sample community, then every movie's stats are recomputed at the end
    old = User.query.filter(User.email.like(f"%@{DOMAIN}"))
    removed = old.count()
    if removed:
        old.delete(synchronize_session=False)  # ratings, reviews, votes, ... go with them (cascade)
        db.session.commit()
        say(f"Removed the previous sample community ({removed} users).")

    # --- 1. the movie pool, most popular first
    pool = load_movie_pool(movies_wanted, say)
    if len(pool) < MIN_MOVIES:
        raise SystemExit(
            f"Only {len(pool)} movies in the database (need {MIN_MOVIES}). "
            "Set the TMDB token in .env so they can be fetched, or run seed_demo.py / seed_data.py first."
        )
    movies = {m.tmdb_id: m for m in Movie.query.filter(Movie.tmdb_id.in_(pool))}
    pool = [mid for mid in pool if mid in movies]
    say(f"Using {len(pool)} movies.")

    genre_count = defaultdict(int)
    for mid in pool:
        for g in movies[mid].genres or []:
            genre_count[g] += 1
    genre_universe = [g for g, c in sorted(genre_count.items(), key=lambda kv: -kv[1]) if c >= 2] or list(genre_count)

    pop = {mid: (rank + 4) ** -0.75 for rank, mid in enumerate(pool)}  # long tail: a few movies get most ratings
    top_pop = max(pop.values())
    quality = {mid: clamp(rng.gauss(3.2, 0.6), 1.6, 4.5) for mid in pool}
    affinity = {mid: [rng.gauss(0, 0.9) for _ in range(CLUSTERS)] for mid in pool}  # who likes it, beyond genre
    gems = pool[-4:]  # obscure movies that the few people who found them loved
    favorites_of_crowd = pool[:4]
    for mid in gems:
        quality[mid] = 4.5
    for mid in favorites_of_crowd:
        quality[mid] = max(quality[mid], 4.0)

    # --- 2. users
    names = make_usernames(rng, users_wanted)
    people = []
    for i, name in enumerate(names):
        r = rng.random()
        if r < 0.85:
            age, kind = rng.uniform(25, 220), "veteran"
        elif r < 0.95:
            age, kind = rng.uniform(8, 25), "recent"
        else:
            age, kind = rng.uniform(0.2, 6.5), "new"
        n_rate = {
            "veteran": int(clamp(rng.lognormvariate(math.log(15), 0.8), 3, 90)),
            "recent": rng.randint(2, 12),
            "new": rng.randint(1, 4),
        }[kind]
        n_fav = rng.choices([1, 2, 3], weights=[3, 5, 2])[0]
        fav = rng.sample(genre_universe, min(n_fav, len(genre_universe)))
        dislike = [rng.choice([g for g in genre_universe if g not in fav] or genre_universe)] if rng.random() < 0.5 else []
        reviewer = rng.random()
        people.append({
            "username": name, "email": f"{name}@{DOMAIN}", "age": age, "kind": kind, "n_rate": n_rate,
            "fav": fav, "dislike": dislike, "cluster": rng.randrange(CLUSTERS),
            "bias": rng.gauss(0, 0.35), "noise": rng.uniform(0.35, 0.65),
            "review_rate": 0.55 if reviewer < 0.15 else 0.22 if reviewer < 0.5 else 0.04,
        })
    t = now()
    db.session.bulk_insert_mappings(User, [{
        "username": p["username"], "email": p["email"], "password_hash": UNUSABLE_PASSWORD, "role": "user",
        "email_verified": True, "onboarding_completed": True, "is_sample": True, "is_suspended": False,
        "created_at": t - timedelta(days=p["age"]),
    } for p in people])
    db.session.commit()
    ids = dict(db.session.query(User.email, User.id).filter(User.email.like(f"%@{DOMAIN}")))
    for p in people:
        p["id"] = ids[p["email"]]
    db.session.bulk_insert_mappings(UserPreferences, [{
        "user_id": p["id"], "genres": p["fav"], "services": rng.sample(SERVICES, rng.randint(1, 3)),
        "region": rng.choices(["PH", "US", "GB"], weights=[8, 1, 1])[0], "language": rng.choices(["en", "fil"], weights=[9, 1])[0],
        "blur_spoilers": rng.random() < 0.3,
    } for p in people])
    db.session.commit()

    # --- 3. ratings
    def weight(p, mid):
        genres = set(movies[mid].genres or [])
        overlap = len(genres & set(p["fav"]))
        w = pop[mid] * (1 + 1.2 * min(overlap, 2)) * math.exp(0.6 * affinity[mid][p["cluster"]])
        if mid in gems:
            w *= 0.12  # hard to find: only a few people ever stumble on them
        return w * (0.35 if genres & set(p["dislike"]) else 1.0)

    rating_rows, planned = [], {}  # planned[(user_id, mid)] = score
    for p in people:
        # weighted choice without replacement: the biggest random keys win
        keys = sorted(((rng.random() ** (1 / weight(p, mid)), mid) for mid in pool), reverse=True)
        chosen = [mid for _, mid in keys[: min(p["n_rate"], len(pool))]]
        window = min(p["age"] - 0.05, 120)
        for mid in chosen:
            genres = set(movies[mid].genres or [])
            overlap = len(genres & set(p["fav"]))
            raw = (quality[mid] + p["bias"] + 0.55 * min(overlap, 2) - (0.7 if genres & set(p["dislike"]) else 0)
                   + 0.7 * affinity[mid][p["cluster"]] + rng.gauss(0, p["noise"]))
            score = int(clamp(round(raw), 1, 5))
            days_ago = max(0.01, window * rng.random() ** 1.3)
            planned[(p["id"], mid)] = (score, t - timedelta(days=days_ago))

    # hidden gems: a handful of fans each, all five stars
    fans = [p for p in people if p["kind"] == "veteran"]
    for mid in gems:
        for p in rng.sample(fans, min(4, len(fans))):
            planned.setdefault((p["id"], mid), (5, t - timedelta(days=rng.uniform(1, 40))))

    for (uid, mid), (score, when) in planned.items():
        rating_rows.append({"user_id": uid, "tmdb_id": mid, "score": score, "status": "active", "created_at": when, "updated_at": when})
    db.session.bulk_insert_mappings(Rating, rating_rows)
    db.session.commit()
    rating_id = {(u, m): i for i, u, m in db.session.query(Rating.id, Rating.user_id, Rating.tmdb_id)
                 .filter(Rating.user_id.in_([p["id"] for p in people]))}
    raters = defaultdict(list)  # movie -> users who rated it
    for (uid, mid) in planned:
        raters[mid].append(uid)
    by_id = {p["id"]: p for p in people}

    # --- 4. reviews
    review_rows, review_meta = [], []
    for (uid, mid), (score, when) in planned.items():
        p = by_id[uid]
        if rng.random() >= p["review_rate"]:
            continue
        length = rng.choices(["short", "medium", "long"], weights=[4, 4, 2] if p["review_rate"] < 0.5 else [2, 4, 4])[0]
        genres = movies[mid].genres or []
        body = make_review_text(rng, movies[mid].title, genres, score, length)
        spoiler = rng.random() < 0.12
        if spoiler:
            body += " " + rng.choice(SPOILER_LINES)
        created = min(when + timedelta(minutes=rng.randint(1, 120)), t)
        quality_r = clamp({"short": 0.35, "medium": 0.55, "long": 0.7}[length] + rng.gauss(0, 0.15) + (0.05 if spoiler else 0), 0.02, 0.99)
        review_rows.append({"rating_id": rating_id[(uid, mid)], "body": body, "contains_spoiler": spoiler,
                            "is_hidden": False, "created_at": created, "updated_at": created})
        review_meta.append((uid, mid, quality_r, created))
    db.session.bulk_insert_mappings(Review, review_rows)
    db.session.commit()
    rid_of_rating = {rid: i for i, rid in db.session.query(Review.id, Review.rating_id)
                     .filter(Review.rating_id.in_(list(rating_id.values())))}
    reviews = []  # (review_id, author_id, movie_id, quality, created)
    for row, (uid, mid, quality_r, created) in zip(review_rows, review_meta):
        reviews.append((rid_of_rating[row["rating_id"]], uid, mid, quality_r, created))

    # --- 5. helpful votes
    plan = {}  # review_id -> list of (voter_id, is_helpful)
    for review_id, author, mid, quality_r, created in reviews:
        audience = [u for u in raters[mid] if u != author]
        if not audience:
            continue
        lam = 0.8 + 18 * (pop[mid] / top_pop) ** 0.8 * (0.4 + quality_r)
        votes = int(rng.expovariate(1 / lam))
        if quality_r > 0.6 and rng.random() < 0.02:
            votes = rng.randint(40, 150)  # a review that took off
        votes = min(votes, len(audience))
        p_helpful = clamp(0.12 + 0.78 * quality_r + rng.gauss(0, 0.05), 0.04, 0.97)
        plan[review_id] = [(v, rng.random() < p_helpful) for v in rng.sample(audience, votes)]

    # the two reviews the Wilson ranking is meant to tell apart, on the most-rated movie that has reviews
    reviewed = defaultdict(list)
    for review in reviews:
        reviewed[review[2]].append(review)
    showcase = None
    candidates = [mid for mid in reviewed if len(reviewed[mid]) >= 2]
    if candidates:
        mid = max(candidates, key=lambda m: len(raters[m]))
        a, b = reviewed[mid][0], reviewed[mid][1]
        big_pool = [u for u in raters[mid] if u != a[1]]
        small_pool = [u for u in raters[mid] if u != b[1]]
        total = min(100, len(big_pool))
        helpful_total = round(total * 0.9)
        plan[a[0]] = [(u, i < helpful_total) for i, u in enumerate(rng.sample(big_pool, total))]
        plan[b[0]] = [(u, True) for u in rng.sample(small_pool, min(3, len(small_pool)))]
        showcase = (mid, a[0], b[0])

    vote_rows = []
    created_at = {rid: c for rid, _, _, _, c in reviews}
    for review_id, votes in plan.items():
        created = created_at[review_id]
        for voter, helpful in votes:
            vote_rows.append({"user_id": voter, "review_id": review_id, "is_helpful": helpful,
                              "created_at": min(created + timedelta(hours=rng.uniform(0.5, 24 * 30)), t)})
    db.session.bulk_insert_mappings(ReviewVote, vote_rows)
    db.session.commit()

    # --- 6. watchlists and favorites
    watch_rows, fav_rows = [], []
    by_user = defaultdict(list)
    for (uid, mid), (score, _) in planned.items():
        by_user[uid].append((mid, score))
    for p in people:
        if rng.random() < 0.35:
            picks = rng.sample(pool, min(rng.randint(2, 8), len(pool)))
            for mid in picks:
                status = rng.choices(["plan", "watched", "on_hold", "dropped"], weights=[60, 25, 8, 7])[0]
                added = t - timedelta(days=rng.uniform(0, min(p["age"], 90)))
                watch_rows.append({"user_id": p["id"], "tmdb_id": mid, "status": status, "added_at": added, "updated_at": added})
        if rng.random() < 0.30:
            loved = [mid for mid, score in by_user[p["id"]] if score == 5]
            for mid in rng.sample(loved, min(len(loved), rng.randint(1, 4))):
                fav_rows.append({"user_id": p["id"], "tmdb_id": mid, "created_at": t - timedelta(days=rng.uniform(0, 60))})
    db.session.bulk_insert_mappings(WatchlistItem, watch_rows)
    db.session.bulk_insert_mappings(Favorite, fav_rows)
    db.session.commit()

    # --- 7. every movie's score from its active ratings (the Bayesian average)
    affected = set(pool) | {m for (m,) in db.session.query(MovieStats.movie_id)}
    for mid in affected:
        update_movie_score(mid)

    return {
        "people": people, "movies": movies, "pool": pool, "gems": gems, "crowd": favorites_of_crowd,
        "ratings": len(rating_rows), "reviews": len(review_rows), "votes": len(vote_rows),
        "watch": len(watch_rows), "favorites": len(fav_rows), "showcase": showcase, "seconds": (now() - t0).total_seconds(),
    }


# ----------------------------------------------------------------------------------- report

def report(info, say):
    people, movies = info["people"], info["movies"]
    say("\n=== Done in %.0f seconds ===" % info["seconds"])
    say(f"Users {len(people)} | ratings {info['ratings']} | reviews {info['reviews']} | votes {info['votes']} | "
        f"watchlist items {info['watch']} | favorites {info['favorites']}")
    per_user = [p["n_rate"] for p in people]
    say(f"Ratings per user: median {statistics.median(per_user):.0f}, most active {max(per_user)}")
    dist = dict(db.session.query(Rating.score, func.count(Rating.id)).join(User, User.id == Rating.user_id)
                .filter(User.email.like(f"%@{DOMAIN}")).group_by(Rating.score))
    total = sum(dist.values()) or 1
    say("Star distribution: " + "  ".join(f"{s}*: {100 * dist.get(s, 0) / total:.0f}%" for s in range(1, 6)))

    say("\n-- Bayesian score: obscure movies with perfect ratings vs. crowd favorites")
    say(f"{'movie':<34}{'ratings':>8}{'average':>9}{'Bayesian':>10}")
    for mid in info["gems"] + info["crowd"]:
        stats = db.session.get(MovieStats, mid)
        if stats:
            kind = "gem" if mid in info["gems"] else "popular"
            say(f"{movies[mid].title[:28] + ' (' + kind + ')':<34}{stats.total_votes:>8}{stats.average_rating:>9.2f}{stats.bayesian_rating:>10.2f}")

    if info["showcase"]:
        mid, big, small = info["showcase"]
        say(f"\n-- Helpfulness ranking on '{movies[mid].title}' (Wilson lower bound)")
        rows = []
        for review_id, in db.session.query(Review.id).join(Rating, Rating.id == Review.rating_id).filter(Rating.tmdb_id == mid):
            votes = db.session.query(func.count(ReviewVote.user_id), func.sum(case((ReviewVote.is_helpful.is_(True), 1), else_=0))) \
                .filter(ReviewVote.review_id == review_id).one()
            n, h = votes[0] or 0, int(votes[1] or 0)
            rows.append((wilson_lower_bound(h, n), h, n, review_id))
        rows.sort(reverse=True)
        for score, h, n, review_id in rows[:5]:
            tag = "  <- 90 of 100" if review_id == big else "  <- 3 of 3" if review_id == small else ""
            say(f"  review {review_id}: {h}/{n} helpful, Wilson {score:.3f}{tag}")
        order = [r[3] for r in rows]
        if big in order and small in order:
            say("  The 90-of-100 review ranks " + ("ABOVE" if order.index(big) < order.index(small) else "BELOW")
                + " the 3-of-3 review (it should rank above).")

    say("\n-- Recommendations for three active users (item-based)")
    from app.services.recommendations import get_recommendations
    active = sorted((p for p in people if p["kind"] == "veteran"), key=lambda p: -p["n_rate"])[:3]
    for p in active:
        recs = get_recommendations(p["id"], limit=3)
        titles = ", ".join(f"{r['title']} ({r['predicted_score']:.1f})" if r.get("predicted_score") else r["title"] for r in recs)
        say(f"  {p['username']} (likes {', '.join(p['fav'])}): {titles or 'no picks'}")

    from app.services.suspicion_service import run_detection
    flagged = run_detection()
    say(f"\n-- Fake-rating detector over this community: {len(flagged)} movie(s) flagged"
        + (" (a genuine community should not trip it)." if not flagged else ": " + str(flagged)))
    say("\nNext: python evaluate_recs.py  (RMSE / MAE / precision against the baseline)")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--users", type=int, default=400, help="how many sample users (default 400)")
    parser.add_argument("--movies", type=int, default=150, help="how many movies in the catalog (default 150)")
    parser.add_argument("--seed", type=int, default=1, help="random seed: the same seed gives the same community")
    args = parser.parse_args()
    if args.users < 20:
        raise SystemExit("Use at least 20 users.")

    app = create_app()
    with app.app_context():
        say = lambda text="": print(text, flush=True)  # noqa: E731
        info = build(args.users, args.movies, args.seed, say)
        report(info, say)


if __name__ == "__main__":
    main()
