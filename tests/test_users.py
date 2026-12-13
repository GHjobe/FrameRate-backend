import pytest

from app.extensions import db
from app.models import Rating, Review, User, WatchlistItem
from app.models.favorite import Favorite
from app.services import tmdb

INCEPTION = {
    "id": 27205, "title": "Inception", "release_date": "2010-07-15", "runtime": 148,
    "overview": "A thief who steals secrets through dreams.",
    "poster_path": "/p.jpg", "backdrop_path": "/b.jpg",
    "genres": [{"id": 878, "name": "Science Fiction"}, {"id": 28, "name": "Action"}],
}


@pytest.fixture()
def fake_tmdb(monkeypatch):
    """Replaces the one function that talks to TMDB, so tests never use the network."""
    def fake_get(path, params=None):
        if path == "/movie/27205":
            return INCEPTION
        raise tmdb.TMDBError("MOVIE_NOT_FOUND", "Movie not found.", 404)

    monkeypatch.setattr(tmdb, "_get", fake_get)


@pytest.fixture()
def signed_in(client):
    response = client.post(
        "/api/auth/register",
        json={"username": "demo", "email": "demo@example.com", "password": "Passw0rd123"},
    )
    assert response.status_code == 201
    return client


def login(client, password):
    return client.post("/api/auth/login", json={"email": "demo", "password": password})


# ---- favorites --------------------------------------------------------------------

def test_add_and_remove_a_favorite(signed_in, fake_tmdb):
    response = signed_in.post("/api/favorites/27205")
    assert response.status_code == 201
    assert response.get_json()["id"] == 27205
    assert signed_in.post("/api/favorites/27205").status_code == 200  # already a favorite

    profile = signed_in.get("/api/users/me/profile").get_json()
    assert [m["id"] for m in profile["favorites"]] == [27205]
    assert profile["counts"]["favorites"] == 1

    assert signed_in.delete("/api/favorites/27205").status_code == 204
    assert signed_in.get("/api/users/me/profile").get_json()["favorites"] == []
    assert signed_in.delete("/api/favorites/27205").status_code == 404


def test_favorites_need_a_login(client, fake_tmdb):
    response = client.post("/api/favorites/27205")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "UNAUTHORIZED"
    assert client.delete("/api/favorites/27205").status_code == 401


def test_favoriting_an_unknown_movie_is_a_404(signed_in, fake_tmdb):
    response = signed_in.post("/api/favorites/999")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "MOVIE_NOT_FOUND"


def test_deleting_a_user_removes_their_favorites(make_user, make_movie):
    user = make_user()
    make_movie()
    db.session.add(Favorite(user_id=user.id, tmdb_id=27205))
    db.session.commit()
    db.session.delete(user)
    db.session.commit()
    assert db.session.query(Favorite).count() == 0


# ---- profile ----------------------------------------------------------------------

def test_profile_has_the_shape_the_frontend_reads(signed_in, make_movie):
    make_movie(tmdb_id=27205, title="Inception", year=2010, genres=["Sci-Fi"])
    user = db.session.query(User).one()
    rating = Rating(user_id=user.id, tmdb_id=27205, score=5)
    db.session.add(rating)
    db.session.commit()
    db.session.add(Review(rating_id=rating.id, body="Great film."))
    db.session.add(WatchlistItem(user_id=user.id, tmdb_id=27205))
    db.session.commit()

    profile = signed_in.get("/api/users/me/profile").get_json()
    assert profile["username"] == "demo"
    assert profile["joined"] == user.created_at.date().isoformat()
    assert profile["counts"] == {"ratings": 1, "reviews": 1, "favorites": 0, "watchlist": 1}
    assert set(profile["ratings"][0]) == {"movie", "score", "date"}
    assert profile["ratings"][0]["movie"]["title"] == "Inception"
    assert profile["ratings"][0]["score"] == 5
    assert set(profile["reviews"][0]) == {"movie", "text", "date"}
    assert profile["reviews"][0]["text"] == "Great film."


def test_profile_skips_hidden_reviews_and_inactive_ratings(signed_in, make_movie):
    make_movie(tmdb_id=1, title="One")
    make_movie(tmdb_id=2, title="Two")
    user = db.session.query(User).one()
    visible = Rating(user_id=user.id, tmdb_id=1, score=4)
    quarantined = Rating(user_id=user.id, tmdb_id=2, score=2, status="quarantined")
    db.session.add_all([visible, quarantined])
    db.session.commit()
    db.session.add(Review(rating_id=visible.id, body="A hidden review", is_hidden=True))
    db.session.add(Review(rating_id=quarantined.id, body="A review on a quarantined rating"))
    db.session.commit()

    profile = signed_in.get("/api/users/me/profile").get_json()
    assert profile["counts"]["ratings"] == 1
    assert profile["reviews"] == []


def test_public_profile_hides_private_details(client, make_user, make_movie):
    user = make_user(username="mia", email="mia@example.com")
    make_movie(tmdb_id=27205, title="Inception")
    db.session.add(WatchlistItem(user_id=user.id, tmdb_id=27205))
    db.session.commit()

    response = client.get(f"/api/users/{user.id}/profile")
    assert response.status_code == 200
    body = response.get_json()
    assert body["username"] == "mia"
    assert "watchlist" not in body["counts"]
    assert "mia@example.com" not in response.get_data(as_text=True)


def test_unknown_public_profile_is_a_404(client):
    response = client.get("/api/users/9999/profile")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "NOT_FOUND"


def test_my_profile_needs_a_login(client):
    response = client.get("/api/users/me/profile")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "UNAUTHORIZED"


# ---- password change --------------------------------------------------------------

def test_change_password(signed_in):
    response = signed_in.put(
        "/api/users/me", json={"currentPassword": "Passw0rd123", "newPassword": "N3wPassword9"}
    )
    assert response.status_code == 200
    assert response.get_json()["username"] == "demo"

    signed_in.post("/api/auth/logout")
    assert login(signed_in, "Passw0rd123").status_code == 401
    assert login(signed_in, "N3wPassword9").status_code == 200


@pytest.mark.parametrize(
    "body,field",
    [
        ({"currentPassword": "Wrong1234", "newPassword": "N3wPassword9"}, "currentPassword"),
        ({"currentPassword": "Passw0rd123", "newPassword": "short1"}, "newPassword"),
        ({"currentPassword": "Passw0rd123", "newPassword": "onlyletters"}, "newPassword"),
        ({"currentPassword": "Passw0rd123", "newPassword": "Passw0rd123"}, "newPassword"),
        ({"newPassword": "N3wPassword9"}, "currentPassword"),
        ({"currentPassword": "Passw0rd123"}, "newPassword"),
    ],
)
def test_change_password_rejects_bad_input(signed_in, body, field):
    response = signed_in.put("/api/users/me", json=body)
    assert response.status_code == 400
    error = response.get_json()["error"]
    assert error["code"] == "VALIDATION"
    assert field in error["fields"]

    signed_in.post("/api/auth/logout")
    assert login(signed_in, "Passw0rd123").status_code == 200  # the old password still works


def test_changing_the_password_needs_a_login(client):
    response = client.put("/api/users/me", json={"currentPassword": "x", "newPassword": "y"})
    assert response.status_code == 401

# ---- username lookup (used by Watch Together) -------------------------------------

def test_lookup_finds_a_user_ignoring_case(client, make_user):
    me = make_user(username="me_user")
    friend = make_user(username="Clert")
    with client.session_transaction() as session:
        session["user_id"] = me.id
    response = client.get("/api/users/lookup?username=  clert ")
    assert response.status_code == 200
    assert response.get_json() == {"id": friend.id, "username": "Clert"}


def test_lookup_errors(client, make_user):
    assert client.get("/api/users/lookup?username=x").status_code == 401
    me = make_user()
    gone = make_user(username="banned", is_suspended=True)
    with client.session_transaction() as session:
        session["user_id"] = me.id
    assert client.get("/api/users/lookup").status_code == 400
    assert client.get("/api/users/lookup?username=nobody").status_code == 404
    assert client.get(f"/api/users/lookup?username={gone.username}").status_code == 404  # suspended users cannot be added


# ---- edit profile: username ---------------------------------------------------------

def test_change_username(signed_in):
    response = signed_in.put("/api/users/me", json={"username": "  new_name_1 "})
    assert response.status_code == 200
    assert response.get_json()["username"] == "new_name_1"
    assert signed_in.get("/api/auth/me").get_json()["username"] == "new_name_1"  # same session, new name

    signed_in.post("/api/auth/logout")
    assert signed_in.post("/api/auth/login", json={"identifier": "new_name_1", "password": "Passw0rd123"}).status_code == 200


def test_username_change_does_not_touch_the_password(signed_in):
    signed_in.put("/api/users/me", json={"username": "another_one"})
    signed_in.post("/api/auth/logout")
    assert signed_in.post("/api/auth/login", json={"identifier": "another_one", "password": "Passw0rd123"}).status_code == 200


@pytest.mark.parametrize("name", ["ab", "x" * 21, "has space", "bad-char!", "", "   "])
def test_username_must_follow_the_signup_rules(signed_in, name):
    response = signed_in.put("/api/users/me", json={"username": name})
    assert response.status_code == 400
    assert "username" in response.get_json()["error"]["fields"]
    assert signed_in.get("/api/auth/me").get_json()["username"] == "demo"


def test_username_must_be_free_ignoring_case(signed_in, make_user):
    make_user(username="TakenName", email="taken@example.com")
    response = signed_in.put("/api/users/me", json={"username": "takenname"})
    assert response.status_code == 400
    assert response.get_json()["error"]["fields"]["username"] == "That username is already taken."


def test_changing_only_the_letter_case_of_your_own_name_is_allowed(signed_in):
    assert signed_in.put("/api/users/me", json={"username": "DEMO"}).status_code == 200
    assert signed_in.get("/api/auth/me").get_json()["username"] == "DEMO"


def test_username_and_password_can_change_together(signed_in):
    body = {"username": "both_changed", "currentPassword": "Passw0rd123", "newPassword": "N3wPassword9"}
    assert signed_in.put("/api/users/me", json=body).status_code == 200
    signed_in.post("/api/auth/logout")
    assert signed_in.post("/api/auth/login", json={"identifier": "both_changed", "password": "N3wPassword9"}).status_code == 200


def test_a_bad_password_blocks_the_username_change_too(signed_in):
    body = {"username": "wont_stick", "currentPassword": "Wrong1234", "newPassword": "N3wPassword9"}
    response = signed_in.put("/api/users/me", json=body)
    assert response.status_code == 400
    assert signed_in.get("/api/auth/me").get_json()["username"] == "demo"  # all or nothing


def test_profile_follows_a_renamed_user(signed_in):
    signed_in.put("/api/users/me", json={"username": "renamed_me"})
    assert signed_in.get("/api/users/me/profile").get_json()["username"] == "renamed_me"
