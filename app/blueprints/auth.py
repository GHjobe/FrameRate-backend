"""Authentication routes: register, login, logout, me. Owner: Dev 3 (API-04).

These routes only handle the web request: read the data, check it, call app/services/
auth_service.py for anything that touches the database, and build the response.

Login is a Flask session cookie that stores the user's id under the key "user_id".
Dev 4 (SEC-03): read session["user_id"] in @login_required.

The password policy comes from Dev 4's app/utils/security.py. The username and email checks
below are kept here until app/utils/errors.py (SEC-02) is on main, so that validate_register
and validate_login from app/utils/validators.py can replace them."""
import re

from flask import Blueprint, g, jsonify, request, session

from app.api_errors import api_error
from app.services.device_service import (
    RegistrationBlocked,
    attach_device_cookie,
    check_registration_allowed,
    record_login_device,
)
from app.services.verification_service import (
    VerificationError,
    send_verification,
    seconds_until_resend,
    verify_token,
)
from app.utils.rbac import login_required
from app.services.auth_service import (
    DuplicateUserError,
    authenticate,
    create_user,
    find_taken_fields,
    get_user,
)
from app.utils.security import check_password_policy

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")  # 20 matches the users.username column
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---- input checks ---------------------------------------------------------------

def _password_problem(password):
    if not password:
        return "Password is required."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    problems = check_password_policy(password)
    return " ".join(problems) if problems else None


def _validation_error(fields):
    return api_error("VALIDATION", "Please fix the highlighted fields.", 400, fields)


# ---- helpers --------------------------------------------------------------------

def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _text(data, key):
    value = data.get(key)
    return value if isinstance(value, str) else ""


def _sign_in(user):
    session.clear()  # start a fresh session so an old one cannot be reused
    session["user_id"] = user.id
    session.permanent = True


# ---- routes ---------------------------------------------------------------------

@bp.post("/register")
def register():
    data = _json_body()
    if data is None:
        return api_error("VALIDATION", "Send the form as JSON.", 400)

    username = _text(data, "username").strip()
    email = _text(data, "email").strip().lower()
    password = _text(data, "password")

    fields = {}
    if not USERNAME_RE.match(username):
        fields["username"] = "Use 3 to 20 letters, numbers or underscores."
    if len(email) > 254 or not EMAIL_RE.match(email):
        fields["email"] = "Enter a valid email address."
    problem = _password_problem(password)
    if problem:
        fields["password"] = problem
    if fields:
        return _validation_error(fields)

    taken = find_taken_fields(username, email)
    if taken:
        return api_error("CONFLICT", "Some details are already in use.", 409, taken)

    # SEC-06 hook: one account per device, and the sign-up limit per network.
    try:
        guard = check_registration_allowed()
    except RegistrationBlocked as blocked:
        return api_error(blocked.code, blocked.message, blocked.status)

    try:
        user = create_user(username, email, password, on_created=guard.link)
    except DuplicateUserError:
        # Two people registering the same name at the same moment, or two tabs of one browser
        # registering at the same moment (the device is already taken by the other one).
        if find_taken_fields(username, email):
            return api_error("CONFLICT", "That username or email is already in use.", 409)
        return api_error("DEVICE_BLOCKED", "This device already has an account. Log in instead.", 409)

    send_verification(user)  # SEC-06: emails the link (or prints it when email is not set up)
    _sign_in(user)
    response = jsonify(user.to_public())
    response.status_code = 201
    return attach_device_cookie(response, guard)


@bp.post("/login")
def login():
    data = _json_body()
    if data is None:
        return api_error("VALIDATION", "Send the form as JSON.", 400)

    # The frontend can send the email or the username, in any of these fields.
    identifier = (_text(data, "email") or _text(data, "username") or _text(data, "identifier")).strip()
    password = _text(data, "password")

    fields = {}
    if not identifier:
        fields["email"] = "Enter your email or username."
    if not password:
        fields["password"] = "Enter your password."
    if fields:
        return _validation_error(fields)

    user = authenticate(identifier, password)
    # One message for "no such user" and "wrong password", so nobody can probe which accounts exist.
    if user is None:
        return api_error("INVALID_CREDENTIALS", "Wrong email or password.", 401)

    _sign_in(user)
    guard = record_login_device(user)  # SEC-06: lets SEC-07 see accounts that share a browser
    return attach_device_cookie(jsonify(user.to_public()), guard)


@bp.post("/logout")
def logout():
    session.clear()
    return "", 204


@bp.get("/me")
def me():
    user = get_user(session.get("user_id"))
    if user is None:
        session.clear()
        return api_error("UNAUTHENTICATED", "You are not logged in.", 401)
    return jsonify(user.to_public())


# ---- email verification (SEC-06) ------------------------------------------------

@bp.post("/verify")
def verify():
    """The link in the email goes to the frontend, which posts the token here. No login needed,
    because people often open the link in another browser than the one they signed up in."""
    data = _json_body()
    token = _text(data, "token").strip() if data is not None else ""
    if not token:
        return _validation_error({"token": "The verification token is required."})
    try:
        user = verify_token(token)
    except VerificationError as error:
        return api_error(error.code, error.message, error.status)
    return jsonify(user.to_public())


@bp.post("/resend")
@login_required
def resend():
    user = g.current_user
    if user.email_verified:
        return jsonify({"sent": False, "message": "Your email is already verified."})
    wait = seconds_until_resend(user)
    if wait:
        response = api_error("RATE_LIMITED", f"Please wait {wait} seconds before asking for another email.", 429)
        response[0].headers["Retry-After"] = str(wait)
        return response
    send_verification(user)
    return jsonify({"sent": True, "message": "We sent you a new verification link."})
