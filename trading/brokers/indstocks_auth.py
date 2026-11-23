"""TOTP token generation primitive for INDstocks.

This module does not persist tokens or coordinate multiple application workers.
Callers must place it behind a single shared token coordinator before production use.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import struct
import threading
import time
from typing import Callable

import requests


TOKEN_URL = "https://api.indstocks.com/generate/token"
_generation_lock = threading.Lock()
_last_generation_at = 0.0


class INDstocksTokenGenerationError(RuntimeError):
    """Sanitized token-generation failure; never includes credentials or response body."""


def generate_totp(secret: str, *, timestamp: float | None = None) -> str:
    """Generate a six-digit SHA-1 TOTP code using the standard 30-second step."""
    if not isinstance(secret, str) or not secret.strip():
        raise ValueError("INDSTOCKS_TOTP_SECRET is not configured.")
    normalized = secret.replace(" ", "").upper()
    try:
        key = base64.b32decode(normalized + "=" * ((8 - len(normalized) % 8) % 8), casefold=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("INDSTOCKS_TOTP_SECRET must be a valid Base32 secret.") from exc
    if not key:
        raise ValueError("INDSTOCKS_TOTP_SECRET is invalid.")
    moment = time.time() if timestamp is None else float(timestamp)
    if moment < 0:
        raise ValueError("TOTP timestamp is invalid.")
    counter = int(moment // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{binary % 1_000_000:06d}"


def generate_access_token(
    *,
    client_id: str | None = None,
    mpin: str | None = None,
    totp_secret: str | None = None,
    session: requests.Session | None = None,
    clock: Callable[[], float] = time.time,
    minimum_interval_seconds: int = 60,
) -> dict:
    """Generate one provider token; caller must securely persist/share it.

    No retries are performed: a bad TOTP attempt counts toward provider lockout.
    The process-local lock is only a safety guard, not a multi-worker distributed lock.
    """
    global _last_generation_at
    client = (client_id if client_id is not None else os.environ.get("INDSTOCKS_CLIENT_ID", "")).strip()
    pin = mpin if mpin is not None else os.environ.get("INDSTOCKS_MPIN", "")
    secret = totp_secret if totp_secret is not None else os.environ.get("INDSTOCKS_TOTP_SECRET", "")
    if not client or not pin or not secret:
        raise ValueError("INDSTOCKS_CLIENT_ID, INDSTOCKS_MPIN and INDSTOCKS_TOTP_SECRET are required.")
    if not isinstance(pin, str) or len(pin) > 128:
        raise ValueError("INDSTOCKS_MPIN configuration is invalid.")
    if isinstance(minimum_interval_seconds, bool) or not isinstance(minimum_interval_seconds, int) or not 60 <= minimum_interval_seconds <= 3600:
        raise ValueError("minimum_interval_seconds must be between 60 and 3,600.")

    now = float(clock())
    with _generation_lock:
        if _last_generation_at and now - _last_generation_at < minimum_interval_seconds:
            raise INDstocksTokenGenerationError("Token generation is rate-limited; reuse the current token.")
        code = generate_totp(secret, timestamp=now)
        try:
            response = (session or requests.Session()).post(
                TOKEN_URL,
                headers={"x-api-key": client, "Content-Type": "application/json", "Accept": "application/json"},
                json={"mpin": pin, "totp": code},
                timeout=(3.05, 12.0),
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise INDstocksTokenGenerationError("INDstocks token-generation request failed.") from exc
        if not response.ok:
            raise INDstocksTokenGenerationError(
                f"INDstocks did not issue a token (HTTP {response.status_code}); no automatic retry was attempted."
            )
        try:
            payload = response.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise INDstocksTokenGenerationError("INDstocks returned an invalid token response.") from exc
        token = payload.get("token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise INDstocksTokenGenerationError("INDstocks response did not contain a token.")
        _last_generation_at = now
        return {"token": token.strip(), "generated_at": int(now), "expires_at": int(now) + 24 * 60 * 60}
