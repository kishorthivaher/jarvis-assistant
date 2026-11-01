"""JARVIS email integration using Brevo."""

import os
import requests


def send_email(to, subject, body, approved=False):
    if not approved:
        return {
            "success": False,
            "message": "User approval is required."
        }

    if not all(isinstance(value, str) and value.strip()
               for value in (to, subject, body)):
        return {
            "success": False,
            "message": "Recipient, subject and body are required."
        }

    if len(to) > 254 or "@" not in to:
        return {
            "success": False,
            "message": "Invalid recipient email."
        }

    api_key = os.environ.get("BREVO_API_KEY")
    sender = os.environ.get("BREVO_SENDER_EMAIL")
    sender_name = os.environ.get("BREVO_SENDER_NAME", "JARVIS")

    if not api_key or not sender:
        return {
            "success": False,
            "message": "Email service is not configured."
        }

    payload = {
        "sender": {
            "name": sender_name,
            "email": sender
        },
        "to": [{"email": to.strip()}],
        "subject": subject.strip(),
        "textContent": body
    }

    try:
        response = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={
                "api-key": api_key,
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
