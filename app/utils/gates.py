"""Checks that run before a user adds content (SEC-06)."""
from app.api_errors import api_error
from app.extensions import db
from app.models import User


def contribution_block(user_id):
    """None when the user may rate or review, otherwise the JSON error response to return.

    Unverified emails cannot rate or review (EMAIL_NOT_VERIFIED, 403) and suspended accounts
    cannot either (ACCOUNT_SUSPENDED, 403). Deleting your own rating or review stays allowed.
    """
    user = db.session.get(User, user_id)
    if user is None:
        return api_error("UNAUTHORIZED", "Authentication required.", 401)
    if user.is_suspended:
        return api_error("ACCOUNT_SUSPENDED", "Your account is suspended.", 403)
    if not user.email_verified:
        return api_error(
            "EMAIL_NOT_VERIFIED",
            "Verify your email address to rate and review movies. Check your inbox, or ask for a new link.",
            403,
        )
    return None