"""Short-lived, action-bound, single-use Owner Mobile challenges.

This module is a persistence primitive only. Callers must verify the Owner
signature over the returned canonical payload before consuming it, and must
obtain the public key from the server-side Owner binding (never from request
data). DELETE ... RETURNING provides atomic one-time consumption in SQLite/
Turso; a bearer token alone is not proof of Owner authority.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any

from security.owner_signatures import OwnerSignatureError, verify_owner_signature


_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_ACTION_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
MAX_TTL_SECONDS = 120


class OwnerChallengeError(ValueError):
    """Raised for invalid challenge parameters or persistence failures."""


@dataclass(frozen=True)
class IssuedOwnerChallenge:
    challenge_id: str
    payload: str
    expires_at: int


def _identifier(value: Any, field: str, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise OwnerChallengeError(f"Invalid {field}.")
    return value


def canonical_challenge_payload(
    *, challenge_id: str, nonce: str, owner_id: str,
    owner_device_id: str, action: str, target_id: str, expires_at: int,
) -> str:
    """Serialize the exact UTF-8 message signed by Android SHA256withECDSA."""
    fields = {
        "action": _identifier(action, "action", _ACTION_RE),
        "challenge_id": _identifier(challenge_id, "challenge ID", _ID_RE),
        "expires_at": int(expires_at),
        "nonce": _identifier(nonce, "nonce", _ID_RE),
        "owner_device_id": _identifier(owner_device_id, "Owner device ID", _ID_RE),
        "owner_id": _identifier(owner_id, "owner ID", _ID_RE),
        "target_id": _identifier(target_id, "target ID", _ID_RE),
        "version": 1,
    }
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def create_owner_challenge_table(db) -> None:
    """Create the additive challenge table without modifying existing records."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_owner_challenges (
            challenge_id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            owner_device_id TEXT NOT NULL,
            action TEXT NOT NULL,
            target_id TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS idx_jarvis_owner_challenges_expiry
        ON jarvis_owner_challenges(expires_at)
    """)


def issue_owner_challenge(
    db, *, owner_id: str, owner_device_id: str, action: str,
    target_id: str, now: int | None = None, ttl_seconds: int = 90,
) -> IssuedOwnerChallenge:
    """Persist and return a random, action-bound challenge for Owner signing."""
    owner_id = _identifier(owner_id, "owner ID", _ID_RE)
    owner_device_id = _identifier(owner_device_id, "Owner device ID", _ID_RE)
    action = _identifier(action, "action", _ACTION_RE)
    target_id = _identifier(target_id, "target ID", _ID_RE)
    if not isinstance(ttl_seconds, int) or not 1 <= ttl_seconds <= MAX_TTL_SECONDS:
        raise OwnerChallengeError("Challenge lifetime must be 1-120 seconds.")

    issued_at = int(time.time()) if now is None else int(now)
    expires_at = issued_at + ttl_seconds
    challenge_id = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(32)
    payload = canonical_challenge_payload(
        challenge_id=challenge_id,
        nonce=nonce,
        owner_id=owner_id,
        owner_device_id=owner_device_id,
        action=action,
        target_id=target_id,
        expires_at=expires_at,
    )
    payload_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    inserted = db.execute(
        """
        INSERT INTO jarvis_owner_challenges (
            challenge_id, owner_id, owner_device_id, action, target_id,
            payload_hash, expires_at, created_at
        )
        SELECT ?, ?, ?, ?, ?, ?, ?, ?
        WHERE EXISTS (
            SELECT 1 FROM jarvis_devices
            WHERE owner_id = ? AND device_id = ?
              AND platform = 'android' AND session_type = 'owner'
              AND is_owner_device = 1 AND revoked_at IS NULL
              AND (session_expires_at IS NULL OR session_expires_at > ?)
        )
        RETURNING challenge_id
        """,
        (
            challenge_id, owner_id, owner_device_id, action, target_id,
            payload_hash, expires_at, issued_at,
            owner_id, owner_device_id, issued_at,
        ),
    ).fetchone()
    if inserted is None:
        raise OwnerChallengeError("Owner device is not active or authorized.")
    return IssuedOwnerChallenge(challenge_id, payload, expires_at)


def consume_owner_challenge(
    db, *, challenge_id: str, payload: str, owner_id: str,
    owner_device_id: str, action: str, target_id: str,
    now: int | None = None,
) -> bool:
    """Atomically consume the exact unexpired challenge after signature checks.

    The caller MUST verify the signature against the registered Owner public
    key before calling this function. Invalid signatures should not consume a
    challenge; valid concurrent replays can succeed only once.
    """
    challenge_id = _identifier(challenge_id, "challenge ID", _ID_RE)
    owner_id = _identifier(owner_id, "owner ID", _ID_RE)
    owner_device_id = _identifier(owner_device_id, "Owner device ID", _ID_RE)
    action = _identifier(action, "action", _ACTION_RE)
    target_id = _identifier(target_id, "target ID", _ID_RE)
    if not isinstance(payload, str) or not payload or len(payload.encode("utf-8")) > 2048:
        raise OwnerChallengeError("Invalid challenge payload.")

    current = int(time.time()) if now is None else int(now)
    payload_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    row = db.execute(
        """
        DELETE FROM jarvis_owner_challenges
        WHERE challenge_id = ?
          AND owner_id = ?
          AND owner_device_id = ?
          AND action = ?
          AND target_id = ?
          AND payload_hash = ?
          AND created_at <= ?
          AND expires_at > ?
          AND EXISTS (
              SELECT 1 FROM jarvis_devices
              WHERE owner_id = jarvis_owner_challenges.owner_id
                AND device_id = jarvis_owner_challenges.owner_device_id
                AND platform = 'android' AND session_type = 'owner'
                AND is_owner_device = 1 AND revoked_at IS NULL
                AND (session_expires_at IS NULL OR session_expires_at > ?)
          )
        RETURNING challenge_id
        """,
        (
            challenge_id, owner_id, owner_device_id, action,
            target_id, payload_hash, current, current, current,
        ),
    ).fetchone()
    return row is not None


def verify_and_consume_owner_challenge(
    db, *, public_key_b64: str, signature_b64: str,
    challenge_id: str, payload: str, owner_id: str,
    owner_device_id: str, action: str, target_id: str,
    now: int | None = None,
) -> bool:
    """Verify the registered Owner key signature, then atomically consume.

    The caller must load public_key_b64 from the server-side immutable Owner
    key registry for this exact owner/device pair. Never pass a request-supplied
    public key. A malformed or invalid signature returns False and leaves the
    challenge available; a valid signature consumes it at most once.
    """
    try:
        valid = verify_owner_signature(public_key_b64, payload, signature_b64)
    except OwnerSignatureError:
        return False
    if not valid:
        return False
    return consume_owner_challenge(
        db,
        challenge_id=challenge_id,
        payload=payload,
        owner_id=owner_id,
        owner_device_id=owner_device_id,
        action=action,
        target_id=target_id,
        now=now,
    )



def verify_and_apply_owner_challenge(
    db, *, public_key_b64: str, signature_b64: str,
    challenge_id: str, payload: str, owner_id: str,
    owner_device_id: str, action: str, target_id: str,
    mutation_sql: str, mutation_params: tuple | list,
    now: int | None = None,
) -> bool:
    """Verify Owner proof and atomically consume its challenge plus one mutation.

    mutation_sql must be a constant authored by trusted server code; never pass
    request-supplied SQL. Both statements are guarded to affect exactly one row.
    A failed challenge or mutation rolls back the entire transaction.
    """
    try:
        valid = verify_owner_signature(public_key_b64, payload, signature_b64)
    except OwnerSignatureError:
        return False
    if not valid:
        return False

    challenge_id = _identifier(challenge_id, "challenge ID", _ID_RE)
    owner_id = _identifier(owner_id, "owner ID", _ID_RE)
    owner_device_id = _identifier(owner_device_id, "Owner device ID", _ID_RE)
    action = _identifier(action, "action", _ACTION_RE)
    target_id = _identifier(target_id, "target ID", _ID_RE)
    if not isinstance(payload, str) or not payload or len(payload.encode("utf-8")) > 2048:
        raise OwnerChallengeError("Invalid challenge payload.")
    if not isinstance(mutation_sql, str) or not mutation_sql.strip():
        raise OwnerChallengeError("A trusted mutation statement is required.")
    if not isinstance(mutation_params, (list, tuple)):
        raise OwnerChallengeError("Mutation parameters must be a list or tuple.")

    current = int(time.time()) if now is None else int(now)
    payload_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    try:
        db.execute_transaction(
            [
                (
                    """
                    DELETE FROM jarvis_owner_challenges
                    WHERE challenge_id = ?
                      AND owner_id = ?
                      AND owner_device_id = ?
                      AND action = ?
                      AND target_id = ?
                      AND payload_hash = ?
                      AND created_at <= ?
                      AND expires_at > ?
                      AND EXISTS (
                          SELECT 1 FROM jarvis_devices
                          WHERE owner_id = jarvis_owner_challenges.owner_id
                            AND device_id = jarvis_owner_challenges.owner_device_id
                            AND platform = 'android' AND session_type = 'owner'
                            AND is_owner_device = 1 AND revoked_at IS NULL
                            AND (session_expires_at IS NULL OR session_expires_at > ?)
                      )
                    """,
                    (
                        challenge_id, owner_id, owner_device_id, action,
                        target_id, payload_hash, current, current, current,
                    ),
                ),
                (mutation_sql, mutation_params),
            ],
            require_changes={0: 1, 1: 1},
        )
    except Exception as error:
        # A zero-row guard means invalid/replayed/expired proof or a stale
        # target. Surface ordinary transaction failures to the trusted caller.
        message = str(error).lower()
        if "integer overflow" in message or "changes()" in message:
            return False
        raise
    return True
