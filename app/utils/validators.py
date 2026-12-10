import re
from typing import Any, cast

from .errors import ValidationError
from .security import check_password_policy

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RATING_STEP = 1  # change to 0.5 if the team picks half stars
MAX_REVIEW_LENGTH = 5000


def _body(data: Any) -> dict[str, Any]:
    if isinstance(data, dict):
        return cast(dict[str, Any], data)
    return {}


def _str_list(value: Any) -> list[str] | None:
    """Returns the value as list[str], or None if it isn't a list of strings."""
    if not isinstance(value, list):
        return None
    items = cast(list[Any], value)
    if not all(isinstance(item, str) for item in items):
        return None
    return cast(list[str], items)


def validate_register(data: Any) -> dict[str, str]:
    body = _body(data)
    errors: dict[str, str] = {}
    email = str(body.get("email", "")).strip().lower()
    username = str(body.get("username", "")).strip()
    raw_password = body.get("password")
    password = raw_password if isinstance(raw_password, str) else ""

    if not EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address."
    if not (3 <= len(username) <= 30):
        errors["username"] = "Username must be 3 to 30 characters."
    if not password:
        errors["password"] = "Password is required."
    else:
        problems = check_password_policy(password)
        if problems:
            errors["password"] = " ".join(problems)

    if errors:
        raise ValidationError(errors)
    return {"email": email, "username": username, "password": password}


def validate_login(data: Any) -> dict[str, str]:
    body = _body(data)
    errors: dict[str, str] = {}
    email = str(body.get("email", "")).strip().lower()
    raw_password = body.get("password")
    password = raw_password if isinstance(raw_password, str) else ""

    if not email:
        errors["email"] = "Email is required."
    if not password:
        errors["password"] = "Password is required."
    if errors:
        raise ValidationError(errors)
    return {"email": email, "password": password}


def validate_rating(data: Any) -> dict[str, Any]:
    body = _body(data)
    raw = body.get("rating", body.get("value"))
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise ValidationError({"rating": "Rating must be a number."})
    try:
        number = float(raw)
    except ValueError:
        raise ValidationError({"rating": "Rating must be a number."}) from None
    if not (1 <= number <= 5) or (number / RATING_STEP) % 1 != 0:
        step = "whole stars" if RATING_STEP == 1 else "half stars"
        raise ValidationError({"rating": f"Rating must be 1 to 5 in {step}."})
    return {"rating": int(number) if RATING_STEP == 1 else number}


def validate_review(data: Any) -> dict[str, Any]:
    payload = _body(data)
    errors: dict[str, str] = {}
    text = str(payload.get("body", payload.get("text", ""))).strip()
    if not text:
        errors["body"] = "Review cannot be empty."
    elif len(text) > MAX_REVIEW_LENGTH:
        errors["body"] = f"Review must be under {MAX_REVIEW_LENGTH} characters."
    if "containsSpoilers" in payload and not isinstance(payload["containsSpoilers"], bool):
        errors["containsSpoilers"] = "Must be true or false."
    if errors:
        raise ValidationError(errors)
    return {
        "body": text,
        "contains_spoilers": bool(payload.get("containsSpoilers", False)),
    }


MAX_PREF_ITEMS = 20  # genres, and streaming services
MAX_PREF_NAME = 40
REGION_RE = re.compile(r"^[A-Z]{2}$")  # a country code such as PH
LANGUAGE_RE = re.compile(r"^[a-z]{2,3}$")  # a language code such as en or fil


def _name_list(value: Any, field: str, errors: dict[str, str]) -> list[str]:
    """A list of short names. People can add their own genres and services, so any text is fine."""
    items = _str_list(value)
    if items is None:
        errors[field] = "Send a list of names."
        return []
    cleaned: list[str] = []
    for item in items:
        name = " ".join(item.split())
        if not name or len(name) > MAX_PREF_NAME:
            errors[field] = f"Each name must be 1 to {MAX_PREF_NAME} characters."
            return []
        if name.lower() not in {c.lower() for c in cleaned}:
            cleaned.append(name)
    if len(cleaned) > MAX_PREF_ITEMS:
        errors[field] = f"Choose at most {MAX_PREF_ITEMS}."
        return []
    return cleaned


def validate_preferences(data: Any) -> dict[str, Any]:
    body = _body(data)
    errors: dict[str, str] = {}

    genres = _name_list(body.get("genres", []), "genres", errors)
    services = _name_list(body.get("services", []), "services", errors)
    region = body.get("region")
    language = body.get("language")
    blur = body.get("blurSpoilers", False)

    if not isinstance(region, str) or not REGION_RE.match(region):
        errors["region"] = "Choose a valid region."
    if not isinstance(language, str) or not LANGUAGE_RE.match(language):
        errors["language"] = "Choose a valid language."
    if not isinstance(blur, bool):
        errors["blurSpoilers"] = "Must be true or false."

    if errors:
        raise ValidationError(errors)
    return {
        "genres": genres,
        "services": services,
        "region": region,
        "language": language,
        "blurSpoilers": blur,
    }


REPORT_REASONS = {"spam", "abuse", "spoiler_not_tagged", "other"}
MOD_ACTIONS = {"dismiss", "hide", "suspend"}
MAX_REPORT_DETAILS = 500
MAX_NOTE_LENGTH = 1000


def validate_report(data: Any) -> dict[str, Any]:
    body = _body(data)
    errors: dict[str, str] = {}

    reason = body.get("reason")
    if not isinstance(reason, str) or reason not in REPORT_REASONS:
        errors["reason"] = "Choose a valid reason."

    raw_details = body.get("details")
    details: str | None = None
    if raw_details is not None:
        if not isinstance(raw_details, str) or len(raw_details) > MAX_REPORT_DETAILS:
            errors["details"] = f"Details must be text under {MAX_REPORT_DETAILS} characters."
        else:
            details = raw_details.strip() or None

    if errors:
        raise ValidationError(errors)
    return {"reason": cast(str, reason), "details": details}


def validate_mod_action(data: Any) -> dict[str, str]:
    body = _body(data)
    errors: dict[str, str] = {}

    action = body.get("action")
    if not isinstance(action, str) or action not in MOD_ACTIONS:
        errors["action"] = "Action must be dismiss, hide, or suspend."

    raw_note = body.get("note")
    note = raw_note.strip() if isinstance(raw_note, str) else ""
    if not note:
        errors["note"] = "A note is required."
    elif len(note) > MAX_NOTE_LENGTH:
        errors["note"] = f"Note must be under {MAX_NOTE_LENGTH} characters."

    if errors:
        raise ValidationError(errors)
    return {"action": cast(str, action), "note": note}