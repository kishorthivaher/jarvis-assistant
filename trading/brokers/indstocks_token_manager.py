"""Encrypted shared broker-token storage with a database-backed refresh lease.

The lease and cooldown are shared by all app workers through Turso/libSQL.
Broker credentials and the AES-GCM encryption key must remain server-side.
"""
from __future__ import annotations

import base64
import os
import secrets
import time
from typing import Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from trading.brokers.indstocks_auth import generate_access_token


BROKER = "indstocks"
TOKEN_LIFETIME_SECONDS = 24 * 60 * 60
REFRESH_BEFORE_SECONDS = 5 * 60
LEASE_SECONDS = 60
GENERATION_COOLDOWN_SECONDS = 60


class TokenManagerError(RuntimeError):
    """Sanitized broker-token storage or refresh error."""


class TokenRefreshInProgress(TokenManagerError):
    """Another worker owns the refresh lease or provider cooldown is active."""


class TokenLeaseLost(TokenManagerError):
    """The worker lost its lease before it could safely publish a token."""


def _encryption_key(value: str | None = None) -> bytes:
    raw = value if value is not None else os.environ.get(
        "INDSTOCKS_TOKEN_ENCRYPTION_KEY", ""
    )
    if not isinstance(raw, str) or not raw.strip():
        raise TokenManagerError(
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY is not configured."
        )
    try:
        key = base64.b64decode(raw.strip(), altchars=b"-_", validate=True)
    except (ValueError, TypeError) as exc:
        raise TokenManagerError(
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY must be Base64-encoded."
        ) from exc
    if len(key) != 32:
        raise TokenManagerError(
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY must decode to 32 bytes."
        )
    return key


class INDstocksTokenManager:
    """Read/reuse a shared token and renew it under one cross-worker lease."""

    def __init__(
        self,
        db,
        *,
        encryption_key: str | None = None,
        client_id: str | None = None,
        mpin: str | None = None,
        totp_secret: str | None = None,
        generator: Callable = generate_access_token,
        clock: Callable[[], float] = time.time,
        lease_seconds: int = LEASE_SECONDS,
        refresh_before_seconds: int = REFRESH_BEFORE_SECONDS,
    ):
        self.db = db
        self.key = _encryption_key(encryption_key)
        self.client_id = (
            client_id if client_id is not None
            else os.environ.get("INDSTOCKS_CLIENT_ID", "")
        )
        self.mpin = (
            mpin if mpin is not None else os.environ.get("INDSTOCKS_MPIN", "")
        )
        self.totp_secret = (
            totp_secret if totp_secret is not None
            else os.environ.get("INDSTOCKS_TOTP_SECRET", "")
        )
        self.generator = generator
        self.clock = clock
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int):
            raise ValueError("lease_seconds must be an integer.")
        if not 30 <= lease_seconds <= 300:
            raise ValueError("lease_seconds must be between 30 and 300.")
        if (
            isinstance(refresh_before_seconds, bool)
            or not isinstance(refresh_before_seconds, int)
            or not 0 <= refresh_before_seconds <= 3600
        ):
            raise ValueError("refresh_before_seconds must be between 0 and 3600.")
        self.lease_seconds = lease_seconds
        self.refresh_before_seconds = refresh_before_seconds

    def _cached_token(self, now: int) -> str | None:
        row = self.db.execute(
            """
            SELECT token_ciphertext, token_nonce, generated_at, expires_at
            FROM jarvis_broker_tokens
            WHERE broker = ?
            """,
            [BROKER],
        ).fetchone()
        if not row or int(row["expires_at"]) <= now + self.refresh_before_seconds:
            return None
        try:
            nonce = base64.b64decode(row["token_nonce"], validate=True)
            ciphertext = base64.b64decode(row["token_ciphertext"], validate=True)
            aad = f"{BROKER}:{int(row['generated_at'])}:{int(row['expires_at'])}".encode()
            token = AESGCM(self.key).decrypt(nonce, ciphertext, aad).decode("utf-8")
        except (ValueError, TypeError, UnicodeDecodeError, InvalidTag) as exc:
            raise TokenManagerError(
                "Stored INDstocks token could not be securely decrypted."
            ) from exc
        if not token.strip():
            raise TokenManagerError("Stored INDstocks token is empty.")
        return token

    def _claim_refresh_lease(self, now: int, lock_token: str) -> bool:
        row = self.db.execute(
            """
            INSERT INTO jarvis_broker_token_locks (
                broker, lock_token, lease_until, last_attempt_at
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(broker)
            DO UPDATE SET
                lock_token = excluded.lock_token,
                lease_until = excluded.lease_until,
                last_attempt_at = excluded.last_attempt_at
            WHERE jarvis_broker_token_locks.lease_until <= ?
              AND jarvis_broker_token_locks.last_attempt_at <= ?
            RETURNING lock_token
            """,
            [
                BROKER,
                lock_token,
                now + self.lease_seconds,
                now,
                now,
                now - GENERATION_COOLDOWN_SECONDS,
            ],
        ).fetchone()
        return bool(row and row.get("lock_token") == lock_token)

    def _save_token_if_lease_owned(
        self, result: dict, now: int, lock_token: str
    ) -> bool:
        token = result.get("token")
        generated_at = result.get("generated_at")
        expires_at = result.get("expires_at")
        checked_at = int(self.clock())
        if (
            not isinstance(token, str) or not token.strip()
            or isinstance(generated_at, bool) or not isinstance(generated_at, int)
            or isinstance(expires_at, bool) or not isinstance(expires_at, int)
            or generated_at > checked_at
            or expires_at <= checked_at + self.refresh_before_seconds
            or expires_at - generated_at != TOKEN_LIFETIME_SECONDS
        ):
            raise TokenManagerError("INDstocks returned invalid token metadata.")

        nonce = secrets.token_bytes(12)
        aad = f"{BROKER}:{generated_at}:{expires_at}".encode()
        ciphertext = AESGCM(self.key).encrypt(nonce, token.strip().encode(), aad)
        row = self.db.execute(
            """
            INSERT INTO jarvis_broker_tokens (
                broker, token_ciphertext, token_nonce,
                generated_at, expires_at, updated_at
            )
            SELECT ?, ?, ?, ?, ?, ?
            WHERE EXISTS (
                SELECT 1 FROM jarvis_broker_token_locks
                WHERE broker = ? AND lock_token = ? AND lease_until > ?
            )
            ON CONFLICT(broker)
            DO UPDATE SET
                token_ciphertext = excluded.token_ciphertext,
                token_nonce = excluded.token_nonce,
                generated_at = excluded.generated_at,
                expires_at = excluded.expires_at,
                updated_at = excluded.updated_at
            WHERE EXISTS (
                SELECT 1 FROM jarvis_broker_token_locks
                WHERE broker = ? AND lock_token = ? AND lease_until > ?
            )
            RETURNING broker
            """,
            [
                BROKER,
                base64.b64encode(ciphertext).decode("ascii"),
                base64.b64encode(nonce).decode("ascii"),
                generated_at,
                expires_at,
                checked_at,
                BROKER,
                lock_token,
                checked_at,
                BROKER,
                lock_token,
                checked_at,
            ],
        ).fetchone()
        return bool(row and row.get("broker") == BROKER)

    def _release_refresh_lease(self, lock_token: str) -> None:
        # Keep last_attempt_at as a shared provider cooldown even on failures.
        self.db.execute(
            """
            UPDATE jarvis_broker_token_locks
            SET lease_until = 0
            WHERE broker = ? AND lock_token = ?
            """,
            [BROKER, lock_token],
        )

    def invalidate_access_token(self, rejected_token: str) -> bool:
        """Delete the cached token only when it is the exact token the broker rejected.

        A delayed 401 from an older request must never erase a newer token
        published by another worker.
        """
        if not isinstance(rejected_token, str) or not rejected_token.strip():
            return False
        row = self.db.execute(
            """
            SELECT token_ciphertext, token_nonce, generated_at, expires_at
            FROM jarvis_broker_tokens
            WHERE broker = ?
            """,
            [BROKER],
        ).fetchone()
        if not row:
            return False
        try:
            nonce = base64.b64decode(row["token_nonce"], validate=True)
            ciphertext = base64.b64decode(row["token_ciphertext"], validate=True)
            generated_at = int(row["generated_at"])
            expires_at = int(row["expires_at"])
            aad = f"{BROKER}:{generated_at}:{expires_at}".encode()
            cached = AESGCM(self.key).decrypt(nonce, ciphertext, aad).decode("utf-8")
        except (ValueError, TypeError, UnicodeDecodeError, InvalidTag) as exc:
            raise TokenManagerError(
                "Stored INDstocks token could not be securely verified."
            ) from exc
        if not secrets.compare_digest(cached, rejected_token.strip()):
            return False
        deleted = self.db.execute(
            """
            DELETE FROM jarvis_broker_tokens
            WHERE broker = ? AND generated_at = ? AND expires_at = ?
              AND token_ciphertext = ? AND token_nonce = ?
            RETURNING broker
            """,
            [
                BROKER, generated_at, expires_at,
                row["token_ciphertext"], row["token_nonce"],
            ],
        ).fetchone()
        if not deleted or deleted.get("broker") != BROKER:
            return False
        # A broker-rejected token warrants one immediate replacement attempt.
        # Keep an active lease intact; once it expires/releases, the next worker
        # may refresh without waiting out the ordinary post-generation cooldown.
        self.db.execute(
            """
            UPDATE jarvis_broker_token_locks
            SET last_attempt_at = MIN(last_attempt_at, ?)
            WHERE broker = ?
            """,
            [int(self.clock()) - GENERATION_COOLDOWN_SECONDS, BROKER],
        )
        return True

    def get_access_token(self) -> str:
        """Return a valid cached token or perform one safely coordinated renewal."""
        now = int(self.clock())
        cached = self._cached_token(now)
        if cached:
            return cached

        if not self.client_id or not self.mpin or not self.totp_secret:
            raise TokenManagerError(
                "INDstocks client ID, MPIN and TOTP secret are not configured."
            )

        lock_token = secrets.token_urlsafe(32)
        if not self._claim_refresh_lease(now, lock_token):
            raise TokenRefreshInProgress(
                "INDstocks token refresh is busy or provider cooldown is active."
            )

        try:
            # Another worker may have published a fresh token just before this
            # lease was claimed; always re-check before consuming a TOTP code.
            cached = self._cached_token(now)
            if cached:
                return cached

            try:
                result = self.generator(
                    client_id=self.client_id,
                    mpin=self.mpin,
                    totp_secret=self.totp_secret,
                    clock=self.clock,
                )
            except TokenManagerError:
                raise
            except Exception as exc:
                raise TokenManagerError(
                    "INDstocks token generation failed. Check broker authentication settings and provider status."
                ) from exc
            if not self._save_token_if_lease_owned(result, now, lock_token):
                raise TokenLeaseLost(
                    "INDstocks refresh lease expired before token publication."
                )
            # Use the current clock after provider I/O; the initial request
            # timestamp may be stale after a slow refresh.
            token = self._cached_token(int(self.clock()))
            if not token:
                raise TokenManagerError(
                    "INDstocks token was stored but could not be read back."
                )
            return token
        finally:
            self._release_refresh_lease(lock_token)
