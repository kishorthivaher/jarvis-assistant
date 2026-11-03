"""Immutable Owner public-key binding persistence primitive.

This module is deliberately not an enrollment endpoint. Its caller must first
complete the separately reviewed, one-time bootstrap ceremony and prove that
the presented Android Keystore key is hardware-backed. Never call this helper
based only on a device bearer token or an ordinary website session.
"""
from __future__ import annotations

import re
import time

from security.owner_signatures import (
    OwnerSignatureError,
    public_key_fingerprint,
    load_owner_public_key,
)


_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class OwnerKeyRegistryError(ValueError):
    """Raised when an Owner public-key binding is invalid."""


def _validate_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise OwnerKeyRegistryError(f"Invalid {field}.")
    return value


def create_owner_key_registry_table(db) -> None:
    """Create an additive, one-row-per-owner immutable key registry."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_owner_keys (
            owner_id TEXT PRIMARY KEY,
            owner_device_id TEXT NOT NULL UNIQUE,
            public_key_b64 TEXT NOT NULL,
            key_fingerprint TEXT NOT NULL UNIQUE,
            algorithm TEXT NOT NULL CHECK (algorithm = 'ECDSA_P256_SHA256'),
            hardware_backed INTEGER NOT NULL CHECK (hardware_backed = 1),
            enrolled_at INTEGER NOT NULL
        )
    """)


def bind_owner_public_key_after_verified_bootstrap(
    db, *, owner_id: str, owner_device_id: str, public_key_b64: str,
    hardware_backed_verified: bool, now: int | None = None,
) -> str | None:
    """Bind a key exactly once, after caller verifies the bootstrap ceremony.

    Returns the fingerprint on success, or None if the owner/device is not an
    active Owner Mobile or a binding already exists. This function intentionally
    cannot replace or rotate an existing key. The boolean is evidence supplied
    by trusted server-side enrollment code, not a client request field.
    """
    owner_id = _validate_id(owner_id, "owner ID")
    owner_device_id = _validate_id(owner_device_id, "Owner device ID")
    if hardware_backed_verified is not True:
        raise OwnerKeyRegistryError("Owner key must be hardware-backed.")
    try:
        load_owner_public_key(public_key_b64)
        fingerprint = public_key_fingerprint(public_key_b64)
    except OwnerSignatureError as error:
        raise OwnerKeyRegistryError("Invalid Owner public key.") from error

    enrolled_at = int(time.time()) if now is None else int(now)
    row = db.execute(
        """
        INSERT INTO jarvis_owner_keys (
            owner_id, owner_device_id, public_key_b64, key_fingerprint,
            algorithm, hardware_backed, enrolled_at
        )
        SELECT ?, ?, ?, ?, 'ECDSA_P256_SHA256', 1, ?
        WHERE EXISTS (
            SELECT 1 FROM jarvis_devices
            WHERE owner_id = ? AND device_id = ?
              AND platform = 'android' AND session_type = 'owner'
              AND is_owner_device = 1 AND revoked_at IS NULL
              AND (session_expires_at IS NULL OR session_expires_at > ?)
        )
        AND NOT EXISTS (
            SELECT 1 FROM jarvis_owner_keys
            WHERE owner_id = ? OR owner_device_id = ?
        )
        RETURNING key_fingerprint
        """,
        (
            owner_id, owner_device_id, public_key_b64, fingerprint,
            enrolled_at, owner_id, owner_device_id, enrolled_at,
            owner_id, owner_device_id,
        ),
    ).fetchone()
    return row["key_fingerprint"] if row else None


def get_owner_public_key(db, *, owner_id: str, owner_device_id: str) -> str | None:
    """Fetch only the key bound to this exact owner/device pair."""
    owner_id = _validate_id(owner_id, "owner ID")
    owner_device_id = _validate_id(owner_device_id, "Owner device ID")
    row = db.execute(
        """
        SELECT public_key_b64 FROM jarvis_owner_keys
        WHERE owner_id = ? AND owner_device_id = ?
        """,
        (owner_id, owner_device_id),
    ).fetchone()
    return row["public_key_b64"] if row else None
