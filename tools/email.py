"""JARVIS plain-text email integration using Brevo.

Sending is disabled unless the caller passes the explicit boolean approval.
The authenticated Flask route is responsible for enforcing owner approval.
"""

import os
import re

import requests


EMAIL_PATTERN = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+"
)


def _valid_email(value):
    return (
        isinstance(value, str)
        and len(value) <= 254
        and EMAIL_PATTERN.fullmatch(value.strip()) is not None
    )


def send_email(to, subject, body, approved=False):
    """Send a plain-text email after explicit approval; never send by default."""
    if approved is not True:
        return {
            "success": False,
            "message": "User approval is required."
        }

    if not _valid_email(to):
        return {
            "success": False,
            "message": "Enter a valid recipient email address."
        }

    if (
        not isinstance(subject, str)
        or not subject.strip()
        or len(subject) > 200
        or "\r" in subject
        or "\n" in subject
    ):
        return {
            "success": False,
            "message": "Subject must be 1-200 characters on one line."
        }

    if not isinstance(body, str) or not body.strip() or len(body) > 10000:
        return {
            "success": False,
            "message": "Email body must be 1-10000 characters."
        }

    api_key = os.environ.get("BREVO_API_KEY", "").strip()
    sender = os.environ.get("BREVO_SENDER_EMAIL", "").strip()
    sender_name = os.environ.get("BREVO_SENDER_NAME", "JARVIS").strip()

    if not api_key or not _valid_email(sender):
        return {
            "success": False,
            "message": "Email service is not configured correctly."
        }

    if not sender_name or len(sender_name) > 70:
        return {
            "success": False,
            "message": "Email sender name is not configured correctly."
        }

    payload = {
        "sender": {"name": sender_name, "email": sender},
        "to": [{"email": to.strip()}],
        "subject": subject.strip(),
        "textContent": body.strip()
    }

    try:
        response = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={
                "api-key": api_key,
                "accept": "application/json",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=15
        )
        if response.status_code in (200, 201, 202):
            return {
                "success": True,
                "message": "Email accepted by Brevo."
            }
        return {
            "success": False,
            "message": "Email service returned an error.",
            "status_code": response.status_code
        }
    except requests.RequestException:
        return {
            "success": False,
            "message": "Email service is temporarily unavailable."
        }
