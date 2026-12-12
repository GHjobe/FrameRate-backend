# Putting FrameRate online (Render, free plan)

This is the setup tested for the demo: a Postgres database, the backend as a Web Service, and the
frontend as a Static Site. The Static Site passes every `/api` request on to the backend, so the
browser only ever talks to one address. That keeps login cookies working and needs no CORS tricks.

```
browser  ->  https://framerate.onrender.com          (Static Site: the Vue app)
                 |  /api/*  is forwarded to
                 v
             https://framerate-api.onrender.com      (Web Service: Flask + gunicorn)
                 |
                 v
             Postgres (Render database)
```

Free plan facts (from Render's docs): a free web service **sleeps after 15 minutes without traffic** and takes
about a minute to wake; its **files are wiped on every restart**, so SQLite cannot be used (that is why the app
uses Postgres here); a free Postgres database **expires 30 days after it is created**.
Do these steps 2 or 3 days before the demo, not on the day.

## 1. Database

Render dashboard -> **New** -> **Postgres**. Name `framerate-db`, pick the region closest to your audience
(for the Philippines: **Singapore**), plan **Free**. When it is ready, copy two addresses from its page:

- **Internal Database URL** (used by the backend)
- **External Database URL** (used from your own computer, for the demo data)

## 2. Backend (Web Service)

**New** -> **Web Service** -> connect the `FrameRate-backend` GitHub repo.

| Setting | Value |
|---|---|
| Region | the same as the database |
| Runtime | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `flask db upgrade && gunicorn run:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 60` |
| Instance Type | Free |

Environment variables (Environment tab):

| Name | Value |
|---|---|
| `PYTHON_VERSION` | `3.14` |
| `FLASK_APP` | `app` |
| `SECRET_KEY` | a long random text: run `python -c "import secrets; print(secrets.token_hex(32))"` |
| `DATABASE_URL` | the **Internal** Database URL |
| `CORS_ORIGINS` | the Static Site address from step 3, e.g. `https://framerate.onrender.com` (set it after step 3) |
| `TMDB_READ_TOKEN` | your TMDB read access token |
| `TMDB_BASE_URL` | `https://api.themoviedb.org/3` |
| `TMDB_IMAGE_BASE` | `https://image.tmdb.org/t/p` |
| `TMDB_TIMEOUT` | `8` |
| `MOVIE_CACHE_DAYS` | `7` |
| `WATCH_CACHE_HOURS` | `24` |
| `LIST_CACHE_MINUTES` | `10` |
| `SESSION_LIFETIME_DAYS` | `7` |
| `SESSION_COOKIE_SECURE` | `true` (the site is https) |
| `PROXY_HOPS` | `1` |
| `SIGNUP_IP_LIMIT` | `500` (behind the proxy many visitors can look like one network; this stops the demo from locking people out) |
| `SCHEDULER_ENABLED` | `false` (a sleeping free service cannot run the schedule; see "Fake-rating job" below) |
| `BREVO_API_KEY` | the API key from section 2b (so verification links are really emailed) |
| `MAIL_SENDER_EMAIL` | the sender address you verified in Brevo, section 2b |
| `MAIL_SENDER_NAME` | `FrameRate` |

Deploy. When it is live, open `https://<your-backend>.onrender.com/api/health`: it should answer `ok`.
The first deploy runs `flask db upgrade`, which creates every table.

## 2b. Real verification emails (Brevo)

Without this, the verification link is only printed in the Render logs. With it, new users get the link in
their inbox. It uses Brevo's HTTPS API (Render's free plan blocks SMTP, so the usual mail-server route would
not work). Free plan: 300 emails a day, no domain needed.

1. Sign up at https://www.brevo.com (do this a day or two early: new accounts are sometimes reviewed first).
2. **Senders, Domains & Dedicated IPs -> Senders -> Add a sender.** Use an address you can open, e.g. your own
   Gmail. Brevo emails that address a confirmation link; click it. This is the only "verification" it needs.
3. **SMTP & API -> API keys -> Generate a new API key.** Copy it once (it is not shown again).
4. In Render, backend service -> Environment, add `BREVO_API_KEY`, `MAIL_SENDER_EMAIL` (the address from step 2,
   exactly) and `MAIL_SENDER_NAME`. Save: the service redeploys.
5. Register a new account with an email you own and check the inbox (and the spam folder).

Good to know:
- Mail sent from a free address like Gmail through Brevo often lands in **spam** the first time. Tell your demo
  audience to check there, or open the link from the account you pre-verified (`demo_user`).
- The free plan adds a small Brevo footer to the email. That is normal.
- If sending fails (wrong key, sender not verified, Brevo down), registering still works and the link is printed
  in the Render logs instead, together with Brevo's reason. The "Resend" button on the banner tries again.
- Never commit the API key. It lives only in Render's Environment tab (and your local `.env` if you test locally).
- Optional `FRONTEND_URL` sets the site address used in the link; by default it is the first `CORS_ORIGINS` entry.

## 3. Frontend (Static Site)

**New** -> **Static Site** -> connect the `FrameRate-frontend` repo.

| Setting | Value |
|---|---|
| Build Command | `npm install && npm run build` |
| Publish Directory | `dist` |

Then open the site's **Redirects/Rewrites** tab and add these two rules, **in this order**:

| # | Source | Destination | Action |
|---|---|---|---|
| 1 | `/api/*` | `https://<your-backend>.onrender.com/api/*` | **Rewrite** |
| 2 | `/*` | `/index.html` | **Rewrite** |

Rule 1 forwards API calls to the backend. Rule 2 lets pages like `/movie/123` load when someone refreshes
or opens a link (the app handles those routes itself).

Go back to the backend's environment and set `CORS_ORIGINS` to the Static Site address, then let it redeploy.

## 4. Demo data

From your own computer, in the backend folder, with the venv active. Use the **External** database URL
(in Command Prompt, no quotes):

```
set DATABASE_URL=postgresql://user:password@host:5432/dbname
python seed_demo.py
```

This creates 25 movies, 40 sample users, four demo accounts, a caught fake-rating attack, a report and a
blocked device. Your local `.env` must have `TMDB_READ_TOKEN` so the movie posters get filled in.
All demo accounts use the password `DemoPass123!`:

| Account | Use it to show |
|---|---|
| `demo_user` | a normal member: ratings, reviews, For You, profile |
| `demo_friend` | add as a friend in Watch Together (similar taste, so a compatibility score) |
| `demo_mod` | the Moderation page: report, flagged movie, shared device |
| `demo_new` | a new unverified account: onboarding and the "verify your email" banner |

Run `python seed_demo.py` again right before the demo to put the Moderation tabs back to how they started.

### A bigger community, for testing the algorithms

`seed_demo.py` gives you a handful of people. To test the Bayesian score, recommendations, compatibility and the
helpfulness ranking you want hundreds, so run this next (same `DATABASE_URL`, and the TMDB token in `.env`
so it can fetch about 150 real movies):

```
python seed_community.py
```

It creates 400 sample users with different tastes who rate, review and vote on each other's reviews, and prints a
report (rating spread, the Bayesian score of obscure vs. popular movies, the helpfulness ranking, example
recommendations, and whether the fake-rating detector was fooled). Options: `--users 800 --movies 250 --seed 2`.
Run it again any time: it replaces the previous sample community and never touches real accounts or the demo accounts.
Do not run `seed_data.py` after it expecting a reset: that script only manages its own 40 users.
`python evaluate_recs.py` then measures the recommender on this data.

### Removing the sample community

```
python remove_community.py --dry-run   # only shows the numbers
python remove_community.py             # shows them and asks you to type yes
```

It removes the 400 sample users (accounts that are marked as samples AND end in `@sample.framerate.local`) with
all their ratings, reviews, helpful votes, watchlists and favorites, then recalculates every affected movie's
score. Real accounts, `demo_*`, `bot_*` and the older `seed_data.py` users are never touched. Use the same
`DATABASE_URL` as when you seeded (for the hosted database: the Render **External** URL).

## 5. Demo day checklist

- **Wake the site up 10 minutes early** by opening it. The first request after a sleep takes about a minute.
  To keep it awake until the demo, a free monitor (for example UptimeRobot) can request
  `https://<your-backend>.onrender.com/api/health` every 5 minutes.
- Log in as each demo account once beforehand, and refresh the page: you should stay logged in.
- **Email verification:** there is no email service, so the verification link is written to the backend's log.
  Render dashboard -> your backend -> **Logs**, search for `email verification`, and open the link it shows
  (it already points at the right address if `CORS_ORIGINS` is correct).
- Real TMDB data (posters, "where to watch") loads only if `TMDB_READ_TOKEN` is set on the backend.

## Fake-rating job

The detector normally runs every 15 minutes inside the app (`SCHEDULER_ENABLED=true`). A free service is asleep
most of the time, so do not rely on that. For the demo the flagged movie is planted by `seed_demo.py`. To run the
detector on demand against the hosted data, from your computer with `DATABASE_URL` set as in step 4:

```
python run_detection.py
```

## If something goes wrong

| Symptom | Likely cause |
|---|---|
| Site loads but every list is empty or errors | The `/api/*` rewrite is missing, in the wrong order, or points at the wrong backend address |
| You log in, but a refresh logs you out | `SESSION_COOKIE_SECURE` is `false` while using https, or the rewrite is not forwarding cookies (check rule 1 is a **Rewrite**, not a Redirect) |
| Backend fails at startup with "Missing or invalid settings" | An environment variable from the table is missing |
| Backend log says `could not translate host name` | `DATABASE_URL` is wrong, or you used the External URL in the service (use Internal) |
| Everyone gets "too many sign-ups from your network" | `SIGNUP_IP_LIMIT` is not set high enough, or `PROXY_HOPS` is wrong |
| Movies show but no pictures or "where to watch" | `TMDB_READ_TOKEN` missing or wrong |
| Opening `/movie/123` directly gives "Not Found" | Rewrite rule 2 (`/*` to `/index.html`) is missing |
| First page load takes about a minute | The free service was asleep. Wait, or use the monitor above |
