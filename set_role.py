"""Give a user the moderator (or admin) role, so you can open the Moderation page.

    python set_role.py <username> moderator
    python set_role.py <username> user          # back to a normal account

There is no sign-up route for moderators on purpose: the role is only ever set here, from the server.
Works on the database in .env (DATABASE_URL), so run it from the repo root with the venv active.
"""
import sys

from sqlalchemy import func

from app import create_app
from app.extensions import db
from app.models import User
from app.models.user import ROLES


def set_role(username, role):
    """Returns the user, or None when there is no such username."""
    if role not in ROLES:
        raise ValueError(f"Role must be one of: {', '.join(ROLES)}")
    user = db.session.query(User).filter(func.lower(User.username) == username.lower()).first()
    if user is None:
        return None
    user.role = role
    db.session.commit()
    return user


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 1
    _, username, role = argv
    app = create_app()
    with app.app_context():
        try:
            user = set_role(username, role)
        except ValueError as error:
            print(error)
            return 1
        if user is None:
            print(f"No user called {username!r}.")
            return 1
        print(f"{user.username} is now a {user.role}. Log out and back in (or refresh) to see the change.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
