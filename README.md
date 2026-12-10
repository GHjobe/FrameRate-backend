# FrameRate backend (Flask)

This is the backend repo. The frontend lives in its own repo, `FrameRate-frontend`.

## Run it (Windows Command Prompt)

```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
flask db upgrade
python run.py
```

Run these from the repo root. Then open http://127.0.0.1:5000/api/health. You should see `"status": "ok"` and `"database": "ok"`.

- `copy .env.example .env` is only needed once. Put your own values in `.env` (it is never committed).
- `flask db upgrade` creates the local database in `instance/` (never committed).
- Run the tests with `pytest` from the repo root.
- To start over with an empty database: stop the server, delete `instance\framerate.db`, run `flask db upgrade`.
- The old `app.py` was replaced by `run.py`. The start command is `python run.py`.

## Connecting the frontend

The two repos talk over HTTP, so run both at the same time.

- The backend runs at http://127.0.0.1:5000 (use `localhost:5000` in the frontend so cookies work).
- The frontend runs at http://localhost:5173. This address is allowed by `CORS_ORIGINS` in `.env`.
- The frontend sends requests with `withCredentials: true`, because login uses a session cookie.
- Open the frontend and call the backend with the same hostname (`localhost` for both, or `127.0.0.1` for both).

## Folder map

```
FrameRate-backend/
  run.py                  starts the server (python run.py)
  .flaskenv               tells the flask command where the app is
  pytest.ini              test settings
  app/
    __init__.py           create_app(): wires everything together
    config.py             settings read from .env
    extensions.py         db and migrate objects, SQLite foreign-key switch
    models/               one file per table (see docs/database-schema.md)
    blueprints/           one file per feature's routes
    utils/                security helpers and validators     (Dev 4)
    services/             ranking and recommendation logic    (Dev 5)
  docs/                   database-schema.md (table diagram)
  migrations/             database change history (commit these files)
  tests/                  pytest tests
```

## Who edits what (keeps merges clean)

| Area | Owner | Files |
|---|---|---|
| App setup, models, auth, TMDB wrapper | Dev 3 | `app/__init__.py`, `config.py`, `extensions.py`, `models/`, `blueprints/auth.py`, `blueprints/movies.py` |
| Security, validation, error handling, logging, preferences | Dev 4 | `app/utils/`, `blueprints/preferences.py` (error-handler and logging files: Dev 4 decides the names) |
| Ranking, ratings, reviews, watchlist | Dev 5 | `app/services/`, `blueprints/ratings.py`, `reviews.py`, `watchlist.py` |

Every blueprint already exists as a file, so you add routes without touching `__init__.py`.
Dev 4 only needs to add two lines in `app/__init__.py`, at the comment marked `SEC-02`.

## Device limit, email verification and fake-rating detection (SEC-06, SEC-07)

- **Register hook:** `blueprints/auth.py` calls `check_registration_allowed()` before creating the user and
  `create_user(..., on_created=guard.link)` so the device and network are saved in the same commit. Dev 3 owns that
  route; the two calls are the only SEC-06 code in it (plus `record_login_device` in login, and the verify and resend routes at the bottom).
- **Frontend must send credentials** on register and login so the `fr_device` cookie is kept. Clearing cookies gives a new
  device ID; that gap is covered by the sign-up limit per network and by the SEC-07 signals.
- **Behind a proxy or load balancer**, add Werkzeug's `ProxyFix` so `request.remote_addr` is the visitor and not the proxy,
  otherwise every sign-up looks like it comes from one network.
- **Verification links** are printed to the server console as `[email verification] To: ... Link: ...` until real email is added.
- **Fake-rating job:** set `SCHEDULER_ENABLED=true` in `.env` to run it every 15 minutes inside the Flask process.
  It stays off by default so `flask db upgrade` and the tests never start it.
- **Try the detector:** `python simulate_attack.py` builds a throwaway in-memory database, injects attacks and a legitimate
  release-night spike, and prints the detection rate and false positives. `--threshold 50` shows the trade-off.
- **Making a moderator:** `python set_role.py <username> moderator` (then log in again). Sign up normally first.
- **Test accounts while developing:** one browser gets one account (SEC-06) and one network gets 3 sign-ups a day. Use a private window for a second account, and put `SIGNUP_IP_LIMIT=50` in `.env`.
- Tunable numbers are in `app/config.py` (`SIGNUP_IP_LIMIT`, `SUSPICION_THRESHOLD`, ...); signal weights are at the top of `app/services/suspicion.py`.

## Changing the database

1. Add or edit a model in `app/models/`. A new model file must also be imported in `app/models/__init__.py`.
2. Run `flask db migrate -m "short description"`. A new file appears in `migrations/versions/`.
3. **Open that file and read it.** Alembic misses some things (for example, expression indexes on SQLite).
4. Run `flask db upgrade`, then `pytest`, then commit the model change **and** the migration file together.

Rules:
- Import the database object with `from app.extensions import db`.
- The `movies` table uses `tmdb_id` as its primary key (there is no `movies.id`).
- Never edit a migration that has been merged. Add a new one.
- If Git or Flask complains about "multiple heads" (two people made a migration at the same time), run
  `flask db merge heads -m "merge heads"` and commit the result.
- After pulling someone else's migration, run `flask db upgrade`.
- Run `pytest` before every push.

## Decisions made in the schema

- **Ratings are whole stars, 1 to 5.** The frontend's star component sets whole numbers. Half stars would need a new migration.
- **Watchlist statuses:** `plan`, `watched`, `on_hold`, `dropped` (the four statuses in the DATA-04 ticket).
- **Movies table is a cache** of TMDB data. Update its rows, never delete them: ratings and watchlist entries point to it. A movie must be saved in this table before it can be rated or added to a watchlist.
- **Ratings have a status** (`active`, `quarantined`, `removed`). Rankings must count `active` ratings only.
- **Usernames and emails are unique ignoring case.**


## API endpoints so far

| Method and path | What it does | Owner |
|---|---|---|
| `GET /api/health` | Server and database check | Dev 3 |
| `GET /api/movies/search?q=...&page=1` | Search TMDB; returns `{results, page, totalPages, totalResults, cached}` | Dev 3 |
| `GET /api/movies/<tmdb_id>` | Movie details (cached in the `movies` table) | Dev 3 |
| `POST /api/auth/register` | Create an account and sign in; body `{username, email, password}` | Dev 3 |
| `POST /api/auth/login` | Sign in; body `{email (or username), password}` | Dev 3 |
| `POST /api/auth/logout` | Sign out (204) | Dev 3 |
| `GET /api/auth/me` | The signed-in user, or 401 | Dev 3 |
| `GET /api/movies/discover?genre=&year=&min_rating=&sort=&page=` | Browse. `genre` is an id or a name, `min_rating` is 0 to 5 stars, `sort` is `popularity`, `top_rated`, `most_rated` or `newest`. Same response shape as search | Dev 3 |
| `GET /api/movies/popular?page=` | TMDB's popular movies, same response shape as search | Dev 3 |
| `GET /api/genres` | `{"genres": [{"id", "name"}]}` for the filters | Dev 3 |
| `GET /api/movies/<tmdb_id>/watch?region=PH` | Where to watch, grouped as `stream`, `rent`, `buy` and `other`, with the JustWatch credit. All four are empty lists when nothing is found | Dev 3 |
| `GET /api/users/me/profile` | Your profile: `{username, joined, counts, favorites, ratings, reviews}`. Login required | Dev 3 |
| `GET /api/users/<id>/profile` | Another user's public profile, same shape, with no watchlist count and no email | Dev 3 |
| `PUT /api/users/me` | Change your password: body `{currentPassword, newPassword}`; returns the user object | Dev 3 |
| `POST /api/favorites/<tmdb_id>` | Add a favorite (201, or 200 if it already was one); returns the movie | Dev 3 |
| `DELETE /api/favorites/<tmdb_id>` | Remove a favorite (204, or 404) | Dev 3 |

The user object is `{id, username, email, role, emailVerified, onboardingCompleted}`.
Errors are `{"error": {"code", "message", "fields"}}`.
The frontend must send requests with `withCredentials: true` so the login cookie is kept.
Login is a session cookie holding `session["user_id"]`.
Dev 5: call `get_or_fetch_movie(tmdb_id)` from `app/services/tmdb.py` before saving a rating or
watchlist entry, because the movie row must exist first.