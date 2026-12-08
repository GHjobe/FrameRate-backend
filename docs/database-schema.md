# Database schema

Tables created by the first migration. Other tables, such as `movie_stats` for the Bayesian ranking
and the backlog tables (review votes, reports), are added later by their owners with their own migrations.

```mermaid
erDiagram
    users ||--o{ ratings : gives
    users ||--o{ watchlist : keeps
    users ||--o| user_preferences : has
    movies ||--o{ ratings : receives
    movies ||--o{ watchlist : "appears in"
    ratings ||--o| reviews : "may have"

    users {
        int id PK
        string username "unique, ignoring case"
        string email "unique, ignoring case"
        string password_hash
        string role "user | moderator | admin"
        bool email_verified
        bool onboarding_completed
        bool is_suspended "set by moderators"
        datetime created_at
    }
    movies {
        int tmdb_id PK
        string title
        int year
        int runtime
        text overview
        string poster_path
        string backdrop_path
        json genres
        datetime fetched_at
    }
    ratings {
        int id PK
        int user_id FK
        int tmdb_id FK
        int score "1 to 5"
        string status "active | quarantined | removed"
        datetime created_at
        datetime updated_at
    }
    reviews {
        int id PK
        int rating_id FK "unique"
        text body
        bool contains_spoiler
        bool is_hidden
        datetime created_at
        datetime updated_at
    }
    watchlist {
        int user_id PK
        int tmdb_id PK
        string status "plan | watched | on_hold | dropped"
        datetime added_at
        datetime updated_at
    }
    user_preferences {
        int user_id PK
        string region
        string language
        bool blur_spoilers
        json genres
        json services
    }
```

## Moderation and security tables

Added by migration `e82d1179f9d4` (SEC-05, SEC-06, SEC-07).

| Table | What it holds |
|---|---|
| `reports` | A user's report of a review. One per user per review. `status`: open, dismissed, actioned |
| `audit_log` | Every moderator action with its required note: `moderator_id`, `action`, `target_type`, `target_id`, `report_id`, `note` |
| `devices` | A browser seen at sign-up or login. Only the SHA-256 hash of the `fr_device` cookie is stored, plus `blocked_attempts` |
| `account_devices` | Which user used which device. `shared = false` is the account the device was registered for; at most one per device (partial unique index). `shared = true` rows are approved extra accounts and accounts that logged in on someone else's browser |
| `device_exceptions` | Devices a moderator approved as shared, with the moderator and a note |
| `signup_ips` | A keyed hash (HMAC with `SECRET_KEY`) of the network each account signed up from. Raw IPs are never stored |
| `email_verifications` | One-time verification tokens (hash only), with `expires_at` and `used_at` |
| `suspicion_cases` | A movie the fake-rating detector flagged: `score`, `z_score`, the four `signals`, the time window, and the moderator's decision |
| `suspicion_case_ratings` | The ratings that were quarantined for a case |

## Rules the database enforces

| Rule | How |
|---|---|
| One rating per user per movie | unique `(user_id, tmdb_id)` on `ratings` |
| Score is 1 to 5 | check constraint on `ratings.score` |
| One review per rating, never blank | unique `rating_id`, check on `body` |
| One watchlist entry per user per movie | composite primary key `(user_id, tmdb_id)` |
| Status values are valid | check constraints on `role`, rating `status`, watchlist `status` |
| Same username or email in a different case is a duplicate | unique index on `lower(username)` and `lower(email)` |
| One report per user per review | unique `(review_id, reporter_id)` on `reports` |
| A device belongs to one account | partial unique index on `account_devices(device_id)` where `shared` is false |
| Deleting a user removes their ratings, reviews, watchlist, and preferences | `ON DELETE CASCADE` |
| A movie that has ratings or watchlist entries cannot be deleted | `ON DELETE RESTRICT` |

A movie must be saved in `movies` before anyone can rate it or add it to a watchlist. The rating and
watchlist endpoints should fetch it through the TMDB wrapper first.

## How the frontend's names map

| Frontend | Database |
|---|---|
| movie `id` | `movies.tmdb_id` |
| movie `synopsis` | `movies.overview` |
| watchlist `movieId`, `dateAdded` | `watchlist.tmdb_id`, `added_at` |
| user `emailVerified`, `onboardingCompleted` | `email_verified`, `onboarding_completed` (the API converts the names) |