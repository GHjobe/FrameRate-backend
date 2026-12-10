"""SEC-04: onboarding options and saved preferences."""
import pytest

from app.extensions import db
from app.models import User, UserPreferences

GOOD = {"genres": ["Sci-Fi", "Drama"], "services": ["Netflix"], "region": "PH", "language": "en", "blurSpoilers": True}


def login_as(client, user):
    with client.session_transaction() as session:
        session["user_id"] = user.id


def test_onboarding_options_are_public(client):
    body = client.get("/api/onboarding/options").get_json()
    assert set(body) == {"genres", "services", "regions", "languages"}
    assert {"id": "PH", "label": "Philippines"} in body["regions"]


def test_preferences_need_a_login(client):
    assert client.get("/api/preferences").status_code == 401
    assert client.put("/api/preferences", json=GOOD).status_code == 401


def test_a_new_user_gets_defaults_and_onboarding_is_not_completed(client, make_user):
    login_as(client, make_user())
    body = client.get("/api/preferences").get_json()
    assert body["genres"] == [] and body["services"] == []
    assert body["region"] == "PH" and body["language"] == "en"
    assert body["onboardingCompleted"] is False


def test_saving_stores_the_choices_and_completes_onboarding(client, make_user):
    user = make_user()
    login_as(client, user)
    response = client.put("/api/preferences", json=GOOD)
    assert response.status_code == 200
    assert response.get_json() == {**GOOD, "onboardingCompleted": True}

    assert client.get("/api/preferences").get_json() == {**GOOD, "onboardingCompleted": True}
    assert client.get("/api/auth/me").get_json()["onboardingCompleted"] is True  # the login screen reads this
    assert db.session.get(User, user.id).onboarding_completed is True

    # saving again changes the same row
    client.put("/api/preferences", json={**GOOD, "genres": ["Horror"], "region": "US", "language": "fil"})
    assert db.session.query(UserPreferences).count() == 1
    assert client.get("/api/preferences").get_json()["genres"] == ["Horror"]


def test_people_can_add_their_own_genres_and_services(client, make_user):
    login_as(client, make_user())
    custom = {**GOOD, "genres": ["Anime", "anime", " K-Drama  "], "services": ["Viu", "Local Cinema Club"]}
    body = client.put("/api/preferences", json=custom).get_json()
    assert body["genres"] == ["Anime", "K-Drama"]  # tidied, and duplicates ignoring case are dropped
    assert body["services"] == ["Viu", "Local Cinema Club"]


def test_an_empty_save_is_how_skip_works(client, make_user):
    user = make_user()
    login_as(client, user)
    response = client.put("/api/preferences", json={"genres": [], "services": [], "region": "PH", "language": "en", "blurSpoilers": False})
    assert response.status_code == 200 and response.get_json()["onboardingCompleted"] is True


@pytest.mark.parametrize(
    "change,field",
    [
        ({"region": "Philippines"}, "region"),
        ({"region": "ph"}, "region"),
        ({"language": "english"}, "language"),
        ({"language": None}, "language"),
        ({"blurSpoilers": "yes"}, "blurSpoilers"),
        ({"genres": "Action"}, "genres"),
        ({"genres": [""]}, "genres"),
        ({"genres": ["x" * 41]}, "genres"),
        ({"services": [1]}, "services"),
        ({"genres": [f"g{i}" for i in range(21)]}, "genres"),
    ],
)
def test_bad_input_is_a_validation_error(client, make_user, change, field):
    login_as(client, make_user())
    response = client.put("/api/preferences", json={**GOOD, **change})
    assert response.status_code == 400
    error = response.get_json()["error"]
    assert error["code"] == "VALIDATION" and field in error["fields"]


def test_rows_with_lists_from_the_seed_script_are_readable(client, make_user):
    user = make_user()
    db.session.add(UserPreferences(user_id=user.id, genres=["Sci-Fi", "Action"], services=["netflix"]))
    db.session.commit()
    login_as(client, user)
    body = client.get("/api/preferences").get_json()
    assert body["genres"] == ["Sci-Fi", "Action"] and body["services"] == ["netflix"]
