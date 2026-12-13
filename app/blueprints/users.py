"""Profile, favorites and password change. Owner: Dev 3 (API-05).

Login is checked with Dev 4's @login_required, which puts the signed-in user in g.current_user."""
from flask import Blueprint, g, jsonify, request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.api_errors import api_error
from app.extensions import db
from app.models import User
from app.blueprints.auth import USERNAME_RE
from app.services.auth_service import get_user
from app.services.profile_service import (
    WrongPasswordError,
    add_favorite,
    build_profile,
    change_password,
    new_password_problem,
    remove_favorite,
)
from app.services.tmdb import TMDBError, movie_to_public
from app.utils.rbac import login_required
from app.utils.security import verify_password

bp = Blueprint("users", __name__, url_prefix="/api")


@bp.get("/users/me/profile")
@login_required
def my_profile():
    return jsonify(build_profile(g.current_user, private=True))


@bp.get("/users/lookup")
@login_required
def lookup_user():
    """Find a user by exact username (ignoring case). Watch Together uses it to add a friend to a party."""
    name = request.args.get("username", "")
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        return api_error("VALIDATION", "Enter a username.", 400, {"username": "Enter a username."})
    user = db.session.query(User).filter(func.lower(User.username) == name.lower()).first()
    if user is None or user.is_suspended:
        return api_error("NOT_FOUND", "No user found with that username.", 404)
    return jsonify({"id": user.id, "username": user.username})


@bp.get("/users/<int:user_id>/profile")
def public_profile(user_id):
    user = get_user(user_id)
    if user is None:
        return api_error("NOT_FOUND", "User not found.", 404)
    return jsonify(build_profile(user, private=False))


@bp.put("/users/me")
@login_required
def update_me():
    """Edit the signed-in user's account. The body may hold either or both of:
      - username                          (3 to 20 letters, digits or underscores; must be free)
      - currentPassword + newPassword     (the current one must be right)
    Nothing is changed unless everything sent is valid. A body with neither is treated as a password
    change, so it reports which password fields are missing."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    wants_username = "username" in data
    wants_password = any(key in data for key in ("currentPassword", "newPassword")) or not wants_username

    fields = {}
    username = None
    if wants_username:
        username = data.get("username")
        username = username.strip() if isinstance(username, str) else ""
        if not USERNAME_RE.match(username):
            fields["username"] = "Use 3 to 20 letters, numbers or underscores."
        elif username.lower() != g.current_user.username.lower() and username_taken(username):
            fields["username"] = "That username is already taken."

    current = new = ""
    if wants_password:
        current = data.get("currentPassword")
        new = data.get("newPassword")
        current = current if isinstance(current, str) else ""
        new = new if isinstance(new, str) else ""
        if not current:
            fields["currentPassword"] = "Enter your current password."
        elif not verify_password(current, g.current_user.password_hash):
            fields["currentPassword"] = "That is not your current password."
        if not new:
            fields["newPassword"] = "Enter a new password."
        else:
            problem = new_password_problem(new)
            if problem:
                fields["newPassword"] = problem
            elif new == current:
                fields["newPassword"] = "Choose a different password."
    if fields:
        return api_error("VALIDATION", "Please fix the highlighted fields.", 400, fields)

    try:
        if wants_username:
            g.current_user.username = username
        if wants_password:
            change_password(g.current_user, current, new)  # commits
        else:
            db.session.commit()
    except IntegrityError:  # someone took the name between the check and the save
        db.session.rollback()
        return api_error("VALIDATION", "Please fix the highlighted fields.", 400, {"username": "That username is already taken."})
    except WrongPasswordError:  # cannot happen after the check above, kept as a safety net
        db.session.rollback()
        return api_error("VALIDATION", "Please fix the highlighted fields.", 400, {"currentPassword": "That is not your current password."})
    return jsonify(g.current_user.to_public())


@bp.post("/favorites/<int:tmdb_id>")
@login_required
def favorite_add(tmdb_id):
    try:
        movie, created = add_favorite(g.current_user.id, tmdb_id)
    except TMDBError as error:
        return api_error(error.code, error.message, error.status)
    return jsonify(movie_to_public(movie)), (201 if created else 200)


@bp.delete("/favorites/<int:tmdb_id>")
@login_required
def favorite_remove(tmdb_id):
    if not remove_favorite(g.current_user.id, tmdb_id):
        return api_error("NOT_FOUND", "That movie is not in your favorites.", 404)
    return "", 204

def username_taken(username):
    return db.session.query(User.id).filter(func.lower(User.username) == username.lower()).first() is not None
