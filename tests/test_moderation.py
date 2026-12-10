"""SEC-05 end to end. These were missing when SEC-06 and SEC-07 were added on top of it."""
import pytest

from app.extensions import db
from app.models import AuditLog, Rating, Report, Review, User


def login_as(client, user):
    with client.session_transaction() as session:
        session["user_id"] = user.id


@pytest.fixture()
def review(make_user, make_movie):
    make_movie(tmdb_id=1, title="Target")
    author = make_user(email_verified=True)
    rating = Rating(user_id=author.id, tmdb_id=1, score=1)
    db.session.add(rating)
    db.session.flush()
    row = Review(rating_id=rating.id, body="Spam spam spam")
    db.session.add(row)
    db.session.commit()
    return row


def test_report_a_review_once(client, make_user, review):
    reporter = make_user()
    login_as(client, reporter)
    created = client.post(f"/api/reviews/{review.id}/report", json={"reason": "spam"})
    assert created.status_code == 201
    assert client.post(f"/api/reviews/{review.id}/report", json={"reason": "abuse"}).status_code == 409
    assert client.post(f"/api/reviews/{review.id}/report", json={"reason": "nonsense"}).status_code == 400
    assert Report.query.count() == 1


def test_you_cannot_report_your_own_review(client, review):
    login_as(client, review.rating.user)
    assert client.post(f"/api/reviews/{review.id}/report", json={"reason": "spam"}).status_code == 400


def test_moderator_hides_a_review_and_it_leaves_the_reviews_list(client, make_user, review):
    login_as(client, make_user())
    client.post(f"/api/reviews/{review.id}/report", json={"reason": "spam"})
    assert [r["id"] for r in client.get("/api/movies/1/reviews").get_json()] == [review.id]

    moderator = make_user(role="moderator")
    login_as(client, moderator)
    listing = client.get("/api/mod/reports").get_json()["reports"]
    assert listing[0]["reportCount"] == 1 and listing[0]["author"]["accountAgeDays"] == 0
    assert listing[0]["reporter"]["username"] and listing[0]["reporter"]["id"]
    report_id = listing[0]["id"]

    assert client.post(f"/api/mod/reports/{report_id}/action", json={"action": "hide"}).status_code == 400  # note needed
    done = client.post(f"/api/mod/reports/{report_id}/action", json={"action": "hide", "note": "Obvious spam"})
    assert done.status_code == 200 and done.get_json()["status"] == "actioned"

    assert [r["body"] for r in client.get("/api/movies/1/reviews").get_json() if r["body"]] == []  # text review is gone
    entry = AuditLog.query.one()
    assert (entry.action, entry.target_type, entry.target_id) == ("hide", "review", review.id)
    entries = client.get("/api/mod/audit-log?action=hide").get_json()["entries"]
    assert len(entries) == 1 and client.get("/api/mod/audit-log?action=suspend").get_json()["entries"] == []


def test_suspending_an_author_blocks_them_and_protects_staff(client, make_user, review):
    login_as(client, make_user())
    client.post(f"/api/reviews/{review.id}/report", json={"reason": "abuse"})
    login_as(client, make_user(role="moderator"))
    report_id = client.get("/api/mod/reports").get_json()["reports"][0]["id"]
    assert client.post(f"/api/mod/reports/{report_id}/action", json={"action": "suspend", "note": "Harassment"}).status_code == 200
    assert db.session.get(User, review.rating.user_id).is_suspended is True
    assert AuditLog.query.one().target_type == "user"

    # suspended accounts are locked out of login-protected routes
    login_as(client, review.rating.user)
    assert client.get("/api/mod/reports").status_code == 403


def test_moderator_routes_need_the_moderator_role(client, make_user):
    assert client.get("/api/mod/reports").status_code == 401
    login_as(client, make_user())
    assert client.get("/api/mod/reports").status_code == 403
    assert client.get("/api/mod/audit-log").status_code == 403
