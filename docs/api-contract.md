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
| 403 | `EMAIL_NOT_VERIFIED` | Tried to rate or review before verifying the email address |
| 403 | `ACCOUNT_SUSPENDED` | A moderator suspended this account |
| 404 | `NOT_FOUND` | Unknown route, review, rating, watchlist item or user |
| 404 | `MOVIE_NOT_FOUND` | TMDB has no such movie |
| 405 | `METHOD_NOT_ALLOWED` | Wrong HTTP method |
| 409 | `CONFLICT` | Already exists (username, email, review) |
| 409 | `DEVICE_BLOCKED` | This browser already has an account (register) |
| 429 | `SIGNUP_LIMITED` | Too many sign-ups from one network recently; try again later (register) |
| 429 | `RATE_LIMITED` | Asked too soon; the `Retry-After` header says how many seconds to wait |
| 400 | `INVALID_TOKEN` | The verification link is unknown or was already replaced |
| 400 | `TOKEN_EXPIRED` | The verification link is older than 24 hours |
| 500 | `INTERNAL_ERROR` | Unexpected server error |
| 503 | `TMDB_NOT_CONFIGURED` | The server has no TMDB token |
| 503 | `TMDB_UNAVAILABLE` | TMDB cannot be reached right now |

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
- **One account per device (SEC-06).** The response sets a cookie `fr_device` (HttpOnly, SameSite=Lax,
  two years). A browser that already has an account gets 409 `DEVICE_BLOCKED`, unless a moderator approved
  it as a shared device. More than 3 sign-ups from one network in 24 hours get 429 `SIGNUP_LIMITED`
  (a soft "try again later", not a ban). Show both messages as they come from the API.
- A verification link is sent (for now printed to the server console as
  `<frontend origin>/verify?token=...`). The frontend page at `/verify` posts the token to
  `POST /api/auth/verify`.
- The frontend must send credentials on this call so the `fr_device` cookie travels (`withCredentials: true`).

### POST /api/auth/login

Body `{identifier, password}`. `email` or `username` work as the field name too.
- 200 User (and the cookie). 400 `VALIDATION`. 401 `INVALID_CREDENTIALS`.
- Also records which browser the user logged in on (the `fr_device` cookie). It never blocks a login.

### POST /api/auth/logout

204, no body. Fine to call when not logged in.

### GET /api/auth/me

200 User. 401 `UNAUTHORIZED`.

### POST /api/auth/verify

No login needed (the link is often opened in another browser). Body `{token}`, the value after `token=` in the link.
- 200 User, now with `emailVerified: true`. Opening the same link again also returns 200.
- 400 `VALIDATION` (no token), 400 `INVALID_TOKEN`, 400 `TOKEN_EXPIRED`.
- Until the email is verified, `PUT /api/movies/<tmdb_id>/rating` and the review routes that create or edit
  a review answer 403 `EMAIL_NOT_VERIFIED`.

### POST /api/auth/resend

Login required. No body. Sends a new verification link and cancels the earlier ones.
- 200 `{sent: true, message}`; 200 `{sent: false, message}` when the email is already verified.
- 401 `UNAUTHORIZED`. 429 `RATE_LIMITED` when asked within 60 seconds of the last email (see `Retry-After`).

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

### GET /api/users/lookup

Login required. Query `username` (exact, ignoring case). Used to add a friend to a Watch Together party.
- 200 `{id, username}`. 400 `VALIDATION`. 401. 404 `NOT_FOUND` (no such user, or the account is suspended).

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

## Preferences and onboarding (SEC-04)

### GET /api/onboarding/options

Public. 200 `{genres, services, regions, languages}`, each a list of `{id, label}`. These are suggestions for the
onboarding page; people can also add their own genres and services.

### GET /api/preferences

Login required. 200 `{genres, services, region, language, blurSpoilers, onboardingCompleted}`.
A user who never saved gets empty lists, region `PH`, language `en`, `blurSpoilers: true` and `onboardingCompleted: false`. 401.

### PUT /api/preferences

Login required. Body `{genres, services, region, language, blurSpoilers}`; saving sets `onboardingCompleted` to true
(so "Skip" is a save with empty lists).
- `genres` and `services`: up to 20 names of 1 to 40 characters each (any text, duplicates ignoring case are dropped).
- `region`: a 2-letter country code such as `PH`. `language`: a 2 or 3 letter code such as `en` or `fil`.
- 200 the saved preferences. 400 `VALIDATION` with `fields`. 401.

## Reports and moderation

Moderator endpoints need the `moderator` or `admin` role: 401 `UNAUTHORIZED` when not logged in,
403 `FORBIDDEN` for a normal user. Every moderator action needs a `note` (1 to 1000 characters) and is written to the audit log.

### POST /api/reviews/<review_id>/report

Login required. Body `{reason, details?}`. `reason` is `spam`, `abuse`, `spoiler_not_tagged` or `other`; `details` is up to 500 characters.
- 201 `{id, status: "open"}`. 400 `VALIDATION`. 404 `NOT_FOUND` (also for a hidden review).
- 409 `CONFLICT` when you already reported this review. 400 `VALIDATION` when it is your own review.

### GET /api/mod/reports

Query `status`: `open` (default), `dismissed`, `actioned` or `all`.
- 200 `{reports: [{id, status, reason, details, createdAt, resolvedAt, reportCount, review: {id, body, isHidden}, author: {id, username, accountAgeDays, isSuspended}, reporter: {id, username}}]}`, newest first, at most 100.

### POST /api/mod/reports/<report_id>/action

Body `{action, note}`. `action` is `dismiss`, `hide` (sets the review's `is_hidden`; it disappears from the reviews list) or `suspend` (suspends the review's author; moderators and admins cannot be suspended).
- 200 `{id, status, action}`. `hide` and `suspend` settle every open report on that review.
- 400 `VALIDATION`. 404 `NOT_FOUND`. 409 `CONFLICT` when the report is already resolved.

### GET /api/mod/audit-log

Query `action`, `moderator` (user id), `from` and `to` (dates like `2026-12-31`).
- 200 `{entries: [{id, moderatorId, action, targetType, targetId, reportId, note, createdAt}]}`, newest first, at most 200.
- Actions written today: `dismiss`, `hide`, `suspend`, `suspicion_confirm`, `suspicion_dismiss`, `device_exception_add`, `device_exception_remove`.

## Fake-rating detection (SEC-07)

A background job (every 15 minutes, when `SCHEDULER_ENABLED=true`) scores each movie's ratings from the last 24 hours from 0 to 100
using four signals: a rating spike against the movie's 30-day average (z-score above 3), the share of 1 and 5 star ratings,
the share from accounts under 7 days old, and the share of raters who share a device or network. At 60 or more, the window's
ratings from new or linked accounts are set to `quarantined` and a case opens. Quarantined ratings do not count in a movie's score,
rankings or stats. Genuine ratings in the same window are left alone.

### GET /api/mod/suspicion

Query `status`: `open` (default), `confirmed`, `dismissed` or `all`.
- 200 `{cases: [{id, tmdbId, title, year, status, score, zScore, signals, ratingCount, ratings, daily, window, createdAt, resolvedAt, resolvedBy, note}]}`, highest score first.
- `signals` is `{spike, extreme, new, linked}`; each is `{value, points}` and the points add up to `score`.
- `ratings` lists up to 100 quarantined ratings: `{ratingId, userId, username, score, status, createdAt, accountAgeDays}` (the age of the account when it rated).
- `daily` is the movie's rating count for each of the last 14 days up to the end of the case window, oldest first: `[{date, count}]`.

### POST /api/mod/suspicion/<tmdb_id>/decision

Body `{decision, note}`. `decision` is `confirm` (the quarantined ratings become `removed`) or `dismiss` (they become `active` again and are not scored again).
- 200 the updated case. 400 `VALIDATION`. 404 `NOT_FOUND` when the movie has no open case.

## Shared devices (SEC-06)

A device that blocked a registration is listed here, so a moderator can approve it as shared (a family laptop, a library computer).
After approval the same browser can register more accounts, and the network limit does not apply to it.

### GET /api/mod/devices

Query `all=1` lists every device; by default only devices that blocked someone or have an exception.
- 200 `{devices: [{id, blockedAttempts, lastBlockedAt, accounts: [{userId, username, shared}], hasException, exceptionNote}]}`.

### POST /api/mod/device-exceptions

Body `{deviceId, note}`.
- 201 the device. 400 `VALIDATION`. 404 `NOT_FOUND`. 409 `CONFLICT` when it already has an exception.

### DELETE /api/mod/device-exceptions/<device_id>

Body `{note}` (a JSON body on DELETE).
- 200 the device, now with `hasException: false`. 404 `NOT_FOUND` when it has no exception.
