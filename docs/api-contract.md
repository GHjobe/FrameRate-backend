# FrameRate API contract

Every endpoint the backend has today, with its request, response and errors.
`tests/test_api_contract.py` fails when a route exists in the code but is missing here, so add a
section for every new route in the same PR.

## Conventions

- **Base path:** `/api`. All bodies are JSON. In development the frontend calls `/api` on its own
  address and Vite passes it on to Flask (`http://127.0.0.1:5000`).
- **Login:** a session cookie named `session` (HttpOnly, SameSite=Lax, lasts `SESSION_LIFETIME_DAYS`).
  Requests must send credentials (`withCredentials: true`). The cookie holds `user_id`.
- **Dates:** ISO 8601 strings, for example `2026-11-20T10:15:00+00:00`. The profile uses `YYYY-MM-DD`.
- **Pages:** `page` runs from 1 to 500.

### Errors

Every error is `{"error": {"code": "...", "message": "...", "fields": {...}}}`.
`fields` maps a field name to its message and may be missing or empty when there is no field error.

| Status | Code | Meaning |
|---|---|---|
| 400 | `VALIDATION` | Bad input; `fields` says which. Some routes still send `VALIDATION_ERROR` (to be renamed) |
| 400 | `RATING_REQUIRED` | Wrote a review before rating the movie |
| 400 | `BAD_REQUEST` | Any other malformed request |
| 401 | `UNAUTHORIZED` | Not logged in |
| 401 | `INVALID_CREDENTIALS` | Wrong password or unknown user (login) |
| 403 | `FORBIDDEN` | Not allowed, for example editing someone else's review |
| 404 | `NOT_FOUND` | Unknown route, review, rating, watchlist item or user |
| 404 | `MOVIE_NOT_FOUND` | TMDB has no such movie |
| 405 | `METHOD_NOT_ALLOWED` | Wrong HTTP method |
| 409 | `CONFLICT` | Already exists (username, email, review) |
| 500 | `INTERNAL_ERROR` | Unexpected server error |
| 503 | `TMDB_NOT_CONFIGURED` | The server has no TMDB token |
| 503 | `TMDB_UNAVAILABLE` | TMDB cannot be reached right now |

Planned: `DEVICE_BLOCKED` (409) on register (SEC-06).

### Objects

**User**: `{id, username, email, role, emailVerified, onboardingCompleted}`. `role` is `user`, `moderator` or `admin`.

**Movie**: `{id, title, year, runtime, synopsis, poster, backdrop, genres, score, ratings}`
- `id` is the TMDB id. `year` and `runtime` (minutes) are `null` when unknown.
- `poster` and `backdrop` are full image URLs, or `""`.
- `genres` is a list of names, for example `["Sci-Fi", "Action"]`.
- `score` is FrameRate's Bayesian score from 0 to 5, `null` until someone rates the movie.
  `ratings` is the number of ratings.
- `GET /api/movies/<tmdb_id>` also adds `distribution`: how many active ratings each star got, `{"1": n, ..., "5": n}`.
- Not provided yet: `certification`, `hd`.

**Movie page**: `{results: [Movie], page, totalPages, totalResults, cached}`. `cached` is `true` when TMDB
was unreachable and the list comes from movies already saved.

**Rating**: `{id, user_id, tmdb_id, score, status, created_at, updated_at}`. `score` is a whole number from 1 to 5.

**Review item**: `{id, rating_id, tmdb_id, user_id, username, score, body, contains_spoiler,
helpful_count, not_helpful_count, wilson_score, user_vote, created_at, updated_at}`
- `user_vote` is `true`, `false` or `null` (the logged-in user's vote).
- A rating without text appears as an item with `id: null`, `body: null`.

**Watchlist item**: `{tmdb_id, title, poster_path, movie, status, added_at, updated_at}`.
`movie` is a full Movie object (use its `poster` for the image). `status` is `plan`, `watched`, `on_hold`
or `dropped`. `poster_path` is TMDB's raw path, not a full URL.

## Health

### GET /api/health

200 `{"status": "ok", "database": "ok"}`. 503 `{"status": "degraded", "database": "error"}`.

## Auth

### POST /api/auth/register

Body `{username, email, password}`. Creates the account and signs the user in (sets the cookie).
- Username: 3 to 20 letters, numbers or underscores. Email: valid, stored in lowercase.
  Password: at least 8 characters with a letter and a number, at most 128.
- 201 User. 400 `VALIDATION` with `fields`. 409 `CONFLICT` with `fields` (`username` and/or `email`,
  compared ignoring capital letters).

### POST /api/auth/login

Body `{identifier, password}`. `email` or `username` work as the field name too.
- 200 User (and the cookie). 400 `VALIDATION`. 401 `INVALID_CREDENTIALS`.

### POST /api/auth/logout

204, no body. Fine to call when not logged in.

### GET /api/auth/me

200 User. 401 `UNAUTHORIZED`.

## Movies

### GET /api/movies/search

Query `q` (up to 100 characters), `page`. An empty `q` returns an empty page without calling TMDB.
- 200 Movie page. 400 `VALIDATION`. 503 `TMDB_NOT_CONFIGURED` / `TMDB_UNAVAILABLE` when nothing is cached.

### GET /api/movies/discover

Query (all optional): `genre` (a genre id or a name such as `Sci-Fi`), `year` (1874 to next year),
`min_rating` (0 to 5 stars), `sort` (`popularity` default, `top_rated`, `most_rated`, `newest`), `page`.
- 200 Movie page. 400 `VALIDATION` with `fields`. 503 `TMDB_*`.

### GET /api/movies/popular

Query `page`. 200 Movie page. 400 `VALIDATION`. 503 `TMDB_*`.

### GET /api/movies/top-rated

FrameRate's own ranking, best Bayesian score first, up to 20. Only movies that have ratings.
200 `[Movie]`.

### GET /api/movies/<tmdb_id>

200 Movie plus `distribution`. 404 `MOVIE_NOT_FOUND`. 503 `TMDB_*` (an older saved copy is returned if there is one).

### GET /api/movies/<tmdb_id>/similar

TMDB's similar movies. Query `page`. 200 Movie page. 400 `VALIDATION`. 404 `MOVIE_NOT_FOUND`. 503 `TMDB_*`.

### GET /api/movies/<tmdb_id>/watch

Where to watch. Query `region`, a 2-letter country code (default `PH`).
200 `{region, link, stream, rent, buy, other, credit}`
- Each of `stream`, `rent`, `buy`, `other` is a list of `{id, name, logo}`; all four are empty lists when
  nothing is found. `link` is a page URL or `null`.
- `credit` is the JustWatch text that must be shown next to the data.
- 400 `VALIDATION` (bad region). 404 `MOVIE_NOT_FOUND`. 503 `TMDB_*`. Cached for `WATCH_CACHE_HOURS`.

### GET /api/genres

200 `{"genres": [{id, name}]}`, sorted by name.

## Ratings

### PUT /api/movies/<tmdb_id>/rating

Login required. Body `{score}`, a whole number from 1 to 5. Creates or changes the user's rating and updates the movie's score.
- 201 Rating (new). 200 Rating (changed). 400 `VALIDATION`. 401. 404 `MOVIE_NOT_FOUND`. 503 `TMDB_*`.

### DELETE /api/movies/<tmdb_id>/rating

Login required. 200 `{"message": "Rating deleted."}`. 401. 404 `NOT_FOUND`.

## Reviews

### GET /api/movies/<tmdb_id>/reviews

Query `sort`: `helpful` (default, best Wilson score first) or `newest`. Text reviews come first, then ratings
without text. Hidden reviews are left out. Works without login (`user_vote` is then `null`).
- 200 `[Review item]`. 400 `VALIDATION_ERROR`.

### POST /api/movies/<tmdb_id>/reviews

Login required. Body `{body, contains_spoiler?}`. The user must have rated the movie first.
- 201 Review item. 400 `RATING_REQUIRED`. 400 `VALIDATION_ERROR` (empty body). 401. 409 `CONFLICT` (already reviewed).

### PUT /api/reviews/<review_id>

Login required, own review only. Body `{body?, contains_spoiler?}`. `PATCH /api/reviews/<review_id>` does the same.
- 200 Review item. 400 `VALIDATION_ERROR`. 401. 403 `FORBIDDEN`. 404 `NOT_FOUND`.

### DELETE /api/reviews/<review_id>

Login required, own review only. 200 `{"message": "Review deleted."}`. 401. 403. 404.

### POST /api/reviews/<review_id>/vote

Login required. Body `{is_helpful}`, `true` or `false`. One vote per user; voting again changes it.
- 201 Review item (new vote). 200 Review item (changed). 400 `VALIDATION_ERROR`. 401. 403 (own review). 404.

### DELETE /api/reviews/<review_id>/vote

Login required. 200 Review item. 401. 404 `NOT_FOUND`.

## Watchlist

### GET /api/watchlist

Login required. Query `status` (optional filter).
200 `{items: [Watchlist item], counts: {plan, watched, on_hold, dropped}}`. `counts` always covers the whole list.
400 `VALIDATION`. 401.

### PUT /api/watchlist/<tmdb_id>

Login required. Body `{status?}` (default `plan`). Adds the movie or changes its status.
- 201 Watchlist item (new). 200 Watchlist item (changed). 400 `VALIDATION`. 401. 404 `MOVIE_NOT_FOUND`. 503 `TMDB_*`.

### DELETE /api/watchlist/<tmdb_id>

Login required. 200 `{"message": "Removed from watchlist."}`. 401. 404 `NOT_FOUND`.

## Recommendations

### GET /api/recommendations

Login required. Query `limit` (1 to 50, default 10), `method` (`item` default, or `user`).
200 `{method, items: [{tmdb_id, title, year, genres, poster_path, predicted_score, reason}]}`
- `reason` is `collaborative`, `genre_match` or `popular`. `predicted_score` can be `null`.
- `poster_path` is TMDB's path, not a full URL.
- 400 `VALIDATION_ERROR`. 401.

## Profile and favorites

### GET /api/users/me/profile

Login required. 200 `{username, joined, counts, favorites, ratings, reviews}`
- `joined` is `YYYY-MM-DD`. `counts` is `{ratings, reviews, favorites, watchlist}`.
- `favorites` is `[Movie]`. `ratings` is `[{movie: Movie, score, date}]`. `reviews` is `[{movie: Movie, text, date}]`.
- Only active ratings and visible reviews count. 401.

### GET /api/users/<user_id>/profile

Public. Same as above for another user, without `counts.watchlist` and without the email. 404 `NOT_FOUND`.

### PUT /api/users/me

Login required. Changes the password. Body `{currentPassword, newPassword}`.
- 200 User. 400 `VALIDATION` with `fields` (`currentPassword` and/or `newPassword`). 401.

### POST /api/favorites/<tmdb_id>

Login required. 201 Movie (new favorite). 200 Movie (already one). 401. 404 `MOVIE_NOT_FOUND`. 503 `TMDB_*`.

### DELETE /api/favorites/<tmdb_id>

Login required. 204, no body. 401. 404 `NOT_FOUND`.

## Watch Together and Compatibility

### GET /api/compatibility/<user_id>

Login required. Compares the logged-in user's ratings with `<user_id>` on shared movies (at least 5 shared movies, using Pearson correlation with shrinkage).
- 200 `{user_id, username, enough_shared, message, shared_count, percentage}`. `percentage` is `null` and `enough_shared` is `false` when fewer than 5 movies are shared.
- 401 `UNAUTHORIZED`. 404 `NOT_FOUND`.

### POST /api/watch-together

Login required. Body `{user_ids, strategy?}`. `user_ids` must have 2 to 8 unique user IDs; `strategy` is `least_misery` (default) or `average`.
- 200 `{strategy, items: [{tmdb_id, title, year, genres, poster_path, group_score, member_scores}]}`.
- 400 `VALIDATION_ERROR`. 401 `UNAUTHORIZED`.

### POST /api/watch-together/queue

Login required. Body `{user_ids, tmdb_id}`. `user_ids` must have 2 to 8 user IDs. Adds the movie (`status: "plan"`) to each member's watchlist if not already there.
- 200 `{tmdb_id, added_user_ids}`.
- 400 `VALIDATION_ERROR`. 401 `UNAUTHORIZED`. 404 `NOT_FOUND`.

## Not built yet

| Ticket | Planned endpoints |
|---|---|
| SEC-04 | `GET` and `PUT /api/preferences`, `GET /api/onboarding/options` |
| SEC-05 | `POST /api/reviews/<id>/report`, `/api/mod/reports`, `/api/mod/audit-log` |
| SEC-06 | `POST /api/auth/verify`, `POST /api/auth/resend`, `DEVICE_BLOCKED` on register |
| SEC-07 | `/api/mod/suspicion` |
