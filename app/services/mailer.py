"""Sending email through Brevo's HTTPS API.

Why the API and not SMTP: free hosting plans (Render included) block the SMTP ports, but plain HTTPS
requests always work. The whole thing is one POST to https://api.brevo.com/v3/smtp/email.

send_email() never raises: it returns True when Brevo accepted the message and False otherwise
(not configured, network error, rejected). The caller decides what a failure means.
"""
import html

import requests
from flask import current_app

BREVO_URL = "https://api.brevo.com/v3/smtp/email"


def mail_configured():
    cfg = current_app.config
    return bool(cfg.get("BREVO_API_KEY") and cfg.get("MAIL_SENDER_EMAIL"))


def send_email(to_email, subject, text, html_body=None):
    """Send one email. Returns True if Brevo accepted it, False if not (the reason is logged)."""
    cfg = current_app.config
    if not mail_configured():
        return False
    payload = {
        "sender": {"name": cfg["MAIL_SENDER_NAME"], "email": cfg["MAIL_SENDER_EMAIL"]},
        "to": [{"email": to_email}],
        "subject": subject,
        "textContent": text,
    }
    if html_body:
        payload["htmlContent"] = html_body
    try:
        response = requests.post(
            BREVO_URL,
            json=payload,
            headers={"api-key": cfg["BREVO_API_KEY"], "accept": "application/json"},
            timeout=cfg["MAIL_TIMEOUT"],
        )
    except requests.RequestException as error:
        current_app.logger.error("Email to %s failed (network): %s", to_email, error)
        return False
    if response.status_code >= 300:
        # Brevo explains itself in the body, e.g. "sender not validated" or "key not found".
        current_app.logger.error("Email to %s rejected by Brevo (%s): %s", to_email, response.status_code, response.text[:300])
        return False
    return True


def verification_email_bodies(username, link):
    """(text, html) for the verification email."""
    name = html.escape(username)
    safe_link = html.escape(link, quote=True)
    text = (
        f"Hi {username},\n\n"
        "Welcome to FrameRate! Confirm your email address to start rating and reviewing movies:\n\n"
        f"{link}\n\n"
        "The link works once and expires in 24 hours. If you did not create this account, ignore this email.\n"
    )
    page = (
        f"<p>Hi {name},</p>"
        "<p>Welcome to FrameRate! Confirm your email address to start rating and reviewing movies.</p>"
        f'<p><a href="{safe_link}" style="display:inline-block;padding:10px 18px;background:#2563eb;'
        'color:#ffffff;text-decoration:none;border-radius:6px;font-weight:600">Verify my email</a></p>'
        f'<p style="font-size:13px;color:#555">Or paste this link into your browser:<br>{safe_link}</p>'
        '<p style="font-size:13px;color:#555">The link works once and expires in 24 hours. '
        "If you did not create this account, ignore this email.</p>"
    )
    return text, page
