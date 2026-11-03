"""Shared device credential lifecycle primitives.

The Flask device-agent routes use these helpers for credential expiry and
retry-stable replacement-token derivation. The Android and Windows clients
implement the staged two-phase rotation protocol. Keep production rollout
coordinated so existing paired devices are not stranded by partial deployment.
"""

import base64
import hashlib
import hmac
import re
import secrets

DEVICE_TOKEN_TTL_SECONDS = 90 * 24 * 60 * 60
ROTATION_PENDING_TTL_SECONDS = 15 * 60
ROTATE_BEFORE_SECONDS = 14 * 24 * 60 * 60
ROTATION_NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{22,128}$")


def hash_device_token(secret_key, token):
    """Match the existing app.py device-token HMAC digest format."""
    if not isinstance(secret_key, str) or not secret_key:
        raise ValueError("A non-empty server secret is required.")
    if not isinstance(token, str) or not token or len(token) > 200:
        raise ValueError("Invalid device token.")
    payload = ("device-token:" + token).encode("utf-8")
    return hmac.new(
        secret_key.encode("utf-8"), payload, hashlib.sha256
    ).hexdigest()


def issue_device_token():
    """Create a high-entropy URL-safe bearer credential."""
    return secrets.token_urlsafe(32)


def credential_expiry(now, ttl_seconds=DEVICE_TOKEN_TTL_SECONDS):
    """Return an absolute expiry; callers must validate the TTL explicitly."""
    if type(now) is not int or now < 0:
        raise ValueError("now must be a non-negative integer.")
    if type(ttl_seconds) is not int or not 60 <= ttl_seconds <= DEVICE_TOKEN_TTL_SECONDS:
        raise ValueError("Credential TTL must be between 60 seconds and 90 days.")
    return now + ttl_seconds


def credential_is_valid(expires_at, now):
    """Legacy NULL expiry remains valid during the coordinated migration."""
    if type(now) is not int or now < 0:
        return False
    if expires_at is None:
        return True
    return type(expires_at) is int and expires_at > now


def derive_rotation_token(secret_key, device_id, previous_token_hash, nonce):
    """Derive a retry-stable replacement token without storing its raw value.

    A client must persist and reuse the same random nonce until it receives the
    rotation response. The server must authenticate the old token and bind the
    nonce to that device in an atomic database update before returning this
    value. This function alone does not implement authorization or replay
    protection.
    """
    if not isinstance(secret_key, str) or len(secret_key) < 32:
        raise ValueError("A server secret of at least 32 characters is required.")
    if not isinstance(device_id, str) or not device_id or len(device_id) > 200:
        raise ValueError("Invalid device identifier.")
    if not isinstance(previous_token_hash, str) or not re.fullmatch(
        r"[0-9a-f]{64}", previous_token_hash
    ):
        raise ValueError("Invalid previous token digest.")
    if not isinstance(nonce, str) or not ROTATION_NONCE_PATTERN.fullmatch(nonce):
        raise ValueError("Invalid rotation nonce.")

    message = (
        "jarvis-device-token-rotation-v1:"
        + device_id + ":" + previous_token_hash + ":" + nonce
    ).encode("utf-8")
    digest = hmac.new(
        secret_key.encode("utf-8"), message, hashlib.sha256
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
