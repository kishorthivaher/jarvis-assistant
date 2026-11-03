"""One-time Owner key bootstrap and immutable key binding.

Bootstrap tokens are created only by a trusted operator-side tool. This module
must never be called from a public Flask route, normal website session, or
device-bearer request. The raw token is returned once; only its SHA-256 hash is
stored. Completion and token consumption happen in one conditional UPDATE.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import time

from security.owner_signatures import (
    OwnerSignatureError,
    public_key_fingerprint,
    load_owner_public_key,
)


_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
MAX_BOOTSTRAP_TTL_SECONDS = 900


class OwnerKeyRegistryError(ValueError):
    """Raised when an Owner bootstrap or public-key binding is invalid."""


def _validate_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise OwnerKeyRegistryError(f"Invalid {field}.")
    return value


def create_owner_key_registry_table(db) -> None:
    """Create the additive one-row-per-owner bootstrap/key registry."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_owner_keys (
            owner_id TEXT PRIMARY KEY,
            owner_device_id TEXT NOT NULL UNIQUE,
            bootstrap_token_hash TEXT NOT NULL UNIQUE,
            bootstrap_expires_at INTEGER NOT NULL,
            public_key_b64 TEXT,
            key_fingerprint TEXT UNIQUE,
            algorithm TEXT,
            hardware_backed INTEGER,
            enrolled_at INTEGER,
            consumed_at INTEGER,
            CHECK (
                (public_key_b64 IS NULL AND key_fingerprint IS NULL
                 AND algorithm IS NULL AND hardware_backed IS NULL
                 AND enrolled_at IS NULL AND consumed_at IS NULL)
                OR
                (public_key_b64 IS NOT NULL AND key_fingerprint IS NOT NULL
                 AND algorithm = 'ECDSA_P256_SHA256' AND hardware_backed = 1
                 AND enrolled_at IS NOT NULL AND consumed_at IS NOT NULL)
            )
        )
    """)


def issue_owner_bootstrap_token(
    db, *, owner_id: str, owner_device_id: str,
    operator_authorized: bool, now: int | None = None,
    ttl_seconds: int = 600,
) -> str | None:
    """Create/refresh a pending bootstrap token from trusted operator code only.

    The caller must be a reviewed offline/ops workflow, not an HTTP handler.
    operator_authorized is a server-side guard, never a request parameter.
    An expired pending token may be replaced for the same Owner device; an
    enrolled key is immutable and cannot be replaced by this operation.
    """
    owner_id = _validate_id(owner_id, "owner ID")
    owner_device_id = _validate_id(owner_device_id, "Owner device ID")
    if operator_authorized is not True:
        raise OwnerKeyRegistryError("Trusted operator authorization is required.")
    if (not isinstance(ttl_seconds, int)
            or not 1 <= ttl_seconds <= MAX_BOOTSTRAP_TTL_SECONDS):
        raise OwnerKeyRegistryError("Bootstrap lifetime must be 1-900 seconds.")

    issued_at = int(time.time()) if now is None else int(now)
    expires_at = issued_at + ttl_seconds
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()

    row = db.execute(
        """
        INSERT INTO jarvis_owner_keys (
            owner_id, owner_device_id, bootstrap_token_hash,
            bootstrap_expires_at
        )
        SELECT ?, ?, ?, ?
        WHERE EXISTS (
            SELECT 1 FROM jarvis_devices
            WHERE owner_id = ? AND device_id = ?
              AND platform = 'android' AND session_type = 'owner'
              AND is_owner_device = 1 AND revoked_at IS NULL
              AND (session_expires_at IS NULL OR session_expires_at > ?)
        )
        ON CONFLICT(owner_id) DO UPDATE SET
            owner_device_id = excluded.owner_device_id,
            bootstrap_token_hash = excluded.bootstrap_token_hash,
            bootstrap_expires_at = excluded.bootstrap_expires_at
        WHERE jarvis_owner_keys.owner_device_id = excluded.owner_device_id
          AND jarvis_owner_keys.public_key_b64 IS NULL
          AND jarvis_owner_keys.bootstrap_expires_at <= ?
        RETURNING owner_id
        """,
        (
            owner_id, owner_device_id, token_hash, expires_at,
            owner_id, owner_device_id, issued_at, issued_at,
        ),
    ).fetchone()
    return token if row else None


def bind_owner_public_key_after_verified_bootstrap(
    db, *, owner_id: str, owner_device_id: str, public_key_b64: str,
    bootstrap_token: str, hardware_backed_verified: bool,
    now: int | None = None,
) -> str | None:
    """Consume the bootstrap token and bind the P-256 key in one atomic UPDATE.

    hardware_backed_verified must come from a server-verified Android key
    attestation verifier. A client-supplied boolean is never acceptable.
    """
    owner_id = _validate_id(owner_id, "owner ID")
    owner_device_id = _validate_id(owner_device_id, "Owner device ID")
    if hardware_backed_verified is not True:
        raise OwnerKeyRegistryError("Server-verified hardware attestation is required.")
    if (not isinstance(bootstrap_token, str) or not bootstrap_token
            or len(bootstrap_token) > 256):
        raise OwnerKeyRegistryError("Invalid Owner bootstrap token.")
    try:
        load_owner_public_key(public_key_b64)
        fingerprint = public_key_fingerprint(public_key_b64)
    except OwnerSignatureError as error:
        raise OwnerKeyRegistryError("Invalid Owner public key.") from error

    current = int(time.time()) if now is None else int(now)
    token_hash = hashlib.sha256(bootstrap_token.encode("utf-8")).hexdigest()
    row = db.execute(
        """
        UPDATE jarvis_owner_keys
        SET public_key_b64 = ?,
            key_fingerprint = ?,
            algorithm = 'ECDSA_P256_SHA256',
            hardware_backed = 1,
            enrolled_at = ?,
            consumed_at = ?
        WHERE owner_id = ?
          AND owner_device_id = ?
          AND bootstrap_token_hash = ?
          AND bootstrap_expires_at > ?
          AND public_key_b64 IS NULL
          AND consumed_at IS NULL
          AND EXISTS (
              SELECT 1 FROM jarvis_devices
              WHERE owner_id = ? AND device_id = ?
                AND platform = 'android' AND session_type = 'owner'
                AND is_owner_device = 1 AND revoked_at IS NULL
                AND (session_expires_at IS NULL OR session_expires_at > ?)
          )
        RETURNING key_fingerprint
        """,
        (
            public_key_b64, fingerprint, current, current,
            owner_id, owner_device_id, token_hash, current,
            owner_id, owner_device_id, current,
        ),
    ).fetchone()
    return row["key_fingerprint"] if row else None


def get_owner_public_key(db, *, owner_id: str, owner_device_id: str) -> str | None:
    """Fetch only an enrolled key bound to this exact owner/device pair."""
    owner_id = _validate_id(owner_id, "owner ID")
    owner_device_id = _validate_id(owner_device_id, "Owner device ID")
    row = db.execute(
        """
        SELECT keys.public_key_b64
        FROM jarvis_owner_keys AS keys
        WHERE keys.owner_id = ?
          AND keys.owner_device_id = ?
          AND keys.consumed_at IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM jarvis_devices AS device
              WHERE device.owner_id = keys.owner_id
                AND device.device_id = keys.owner_device_id
                AND device.platform = 'android'
                AND device.session_type = 'owner'
                AND device.is_owner_device = 1
                AND device.revoked_at IS NULL
                AND (
                    device.session_expires_at IS NULL
                    OR device.session_expires_at > ?
                )
          )
        """,
        (owner_id, owner_device_id, int(time.time())),
    ).fetchone()
    return row["public_key_b64"] if row else None
