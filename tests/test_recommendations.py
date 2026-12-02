import pytest

from app import create_app
from app.config import Config
from app.extensions import db
from app.models.movie import Movie
from app.models.preferences import UserPreferences
from app.models.rating import Rating
from app.models.user import User


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "test-secret"


@pytest.fixture
def client():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.session.remove()
        db.drop_all()


def _seed_sample_graph():
    movies = [
        Movie(tmdb_id=1, title="Sci-Fi A", year=2020, genres=["Sci-Fi"]),
        Movie(tmdb_id=2, title="Sci-Fi B", year=2021, genres=["Sci-Fi"]),
        Movie(tmdb_id=3, title="Sci-Fi C", year=2022, genres=["Sci-Fi"]),
        Movie(tmdb_id=4, title="Sci-Fi D", year=2023, genres=["Sci-Fi"]),
        Movie(tmdb_id=5, title="Drama A", year=2019, genres=["Drama"]),
    ]
    db.session.add_all(movies)

    users = []
    for i in range(1, 6):
        u = User(
            username=f"user_{i}",
            email=f"user_{i}@test.local",
            password_hash="hashed",
            email_verified=True,
            onboarding_completed=True,
            is_sample=True,
        )
        db.session.add(u)
        users.append(u)
    db.session.flush()

    # Target user (users[0]) rated movies 1, 2, 3
    target = users[0]
    db.session.add_all([
        Rating(user_id=target.id, tmdb_id=1, score=5, status="active"),
        Rating(user_id=target.id, tmdb_id=2, score=5, status="active"),
        Rating(user_id=target.id, tmdb_id=3, score=2, status="active"),
    ])

    # Other 4 users share movies 1, 2, 3 and also rated movie 4 (high) and 5 (low)
    for u in users[1:]:
        db.session.add_all([
            Rating(user_id=u.id, tmdb_id=1, score=5, status="active"),
            Rating(user_id=u.id, tmdb_id=2, score=5, status="active"),
            Rating(user_id=u.id, tmdb_id=3, score=2, status="active"),
            Rating(user_id=u.id, tmdb_id=4, score=5, status="active"),
            Rating(user_id=u.id, tmdb_id=5, score=1, status="active"),
        ])

    db.session.commit()
    return target.id


def test_recommendations_requires_login(client):
    res = client.get("/api/recommendations")
    assert res.status_code == 401


def test_recommendations_validation(client):
    with client.session_transaction() as sess:
        sess["user_id"] = 1

    res_limit = client.get("/api/recommendations?limit=0")
    assert res_limit.status_code == 400

    res_method = client.get("/api/recommendations?method=invalid")
    assert res_method.status_code == 400


def test_recommendations_item_and_user_based(client):
    with client.application.app_context():
        target_id = _seed_sample_graph()

    with client.session_transaction() as sess:
        sess["user_id"] = target_id

    for method in ("item", "user"):
        res = client.get(f"/api/recommendations?method={method}&limit=5")
        assert res.status_code == 200
        data = res.get_json()
        assert data["method"] == method

        returned_ids = [item["tmdb_id"] for item in data["items"]]
        # Already-rated movies (1, 2, 3) should not be recommended
        assert 1 not in returned_ids
        assert 2 not in returned_ids
        assert 3 not in returned_ids
        # Movie 4 should rank ahead of Movie 5
        assert returned_ids[0] == 4


def test_recommendations_cold_start_fallback(client):
    with client.application.app_context():
        db.session.add_all([
            Movie(tmdb_id=10, title="Horror Film", year=2020, genres=["Horror"]),
            Movie(tmdb_id=11, title="Comedy Film", year=2021, genres=["Comedy"]),
        ])
        new_user = User(
            username="newbie",
            email="newbie@test.local",
            password_hash="hashed",
            email_verified=True,
            onboarding_completed=True,
        )
        db.session.add(new_user)
        db.session.flush()
        db.session.add(UserPreferences(user_id=new_user.id, genres=["Comedy"], services=["netflix"]))
        db.session.commit()
        uid = new_user.id

    with client.session_transaction() as sess:
        sess["user_id"] = uid

    res = client.get("/api/recommendations?limit=2")
    assert res.status_code == 200
    items = res.get_json()["items"]
    assert len(items) == 2
    assert items[0]["tmdb_id"] == 11
    assert items[0]["reason"] == "genre_match"