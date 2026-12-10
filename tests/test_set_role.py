import pytest

from set_role import set_role


def test_set_role_changes_the_role_ignoring_case(make_user):
    user = make_user(username="Marc")
    assert set_role("marc", "moderator").role == "moderator"
    assert user.role == "moderator"
    assert set_role("MARC", "user").role == "user"


def test_set_role_unknown_user_and_bad_role(make_user):
    make_user(username="marc")
    assert set_role("nobody", "moderator") is None
    with pytest.raises(ValueError):
        set_role("marc", "superuser")
