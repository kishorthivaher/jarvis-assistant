
"""JARVIS authentication and PIN security module."""

import hashlib
import hmac
import os
import re
import secrets
import time

from datetime import datetime
from zoneinfo import ZoneInfo


class JarvisAuth:
    """Manage JARVIS PIN authentication and OTP recovery."""

    def __init__(
        self,
        db,
        secret_key=None,
        initial_pin=None,
        email_sender=None,
        pin_iterations=310000,
        otp_expiry_seconds=300,
        otp_resend_seconds=60,
        otp_max_attempts=5,
        login_max_attempts=5,
        login_lock_seconds=300,
    ):
        self.db = db
        # An explicitly supplied empty key must remain empty (fail closed);
        # only None requests environment-based configuration.
        self.secret_key = (
            secret_key
            if secret_key is not None
            else os.environ.get("SECRET_KEY", "")
        )
        self.initial_pin = (
            initial_pin
            if initial_pin is not None
            else os.environ.get("JARVIS_PIN", "")
        )
        self.email_sender = email_sender

        self.pin_iterations = pin_iterations
        self.otp_expiry_seconds = otp_expiry_seconds
        self.otp_resend_seconds = otp_resend_seconds
        self.otp_max_attempts = otp_max_attempts
        self.login_max_attempts = login_max_attempts
        self.login_lock_seconds = login_lock_seconds

        self.timezone = ZoneInfo("Asia/Kolkata")

    def get_status(self):
        return {
            "ready": bool(self.secret_key),
            "pin_configured": bool(self.initial_pin),
            "recovery_configured": self.email_sender is not None,
        }

    def _now(self):
        return int(time.time())

    def _current_time(self):
        return datetime.now(self.timezone).isoformat()

    # -----------------------------------------------------
    # PIN SECURITY
    # -----------------------------------------------------

    def hash_pin(self, pin, salt):
        if not isinstance(pin, str):
            raise ValueError("PIN must be a string.")

        if not re.fullmatch(r"[0-9]{6}", pin):
            raise ValueError("PIN must contain exactly 6 digits.")

        return hashlib.pbkdf2_hmac(
            "sha256",
            pin.encode("utf-8"),
            bytes.fromhex(salt),
            self.pin_iterations,
        ).hex()

    def initialize_first_pin(self):
        # Generate a candidate PIN record, then let the database's unique
        # primary key arbitrate concurrent worker startup. A read-then-insert
        # sequence can race when multiple Flask workers boot together.
        if not isinstance(self.initial_pin, str) or not re.fullmatch(
            r"[0-9]{6}", self.initial_pin
        ):
            raise RuntimeError(
                "First PIN setup requires a 6-digit JARVIS_PIN."
            )

        salt = secrets.token_hex(16)
        pin_hash = self.hash_pin(self.initial_pin, salt)

        self.db.execute(
            """
            INSERT INTO jarvis_security (
                id, pin_salt, pin_hash, created_at
            )
            VALUES (1, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            [salt, pin_hash, self._current_time()],
        )

        # Whether this worker inserted the row or another worker won the
        # race, initialization succeeds only when the singleton row exists.
        existing = self.db.execute(
            "SELECT id FROM jarvis_security WHERE id = 1"
        ).fetchone()
        return existing is not None

    def verify_pin(self, pin):
        if not isinstance(pin, str):
            return False

        if not re.fullmatch(r"[0-9]{6}", pin):
            return False

        row = self.db.execute(
            """
            SELECT pin_salt, pin_hash
            FROM jarvis_security
            WHERE id = 1
            """
        ).fetchone()

        if not row:
            return False

        calculated = self.hash_pin(pin, row["pin_salt"])

        return hmac.compare_digest(
            calculated,
            row["pin_hash"],
        )

    def update_pin(self, new_pin):
        if not isinstance(new_pin, str):
            return False

        if not re.fullmatch(r"[0-9]{6}", new_pin):
            return False

        try:
            salt = secrets.token_hex(16)
            pin_hash = self.hash_pin(new_pin, salt)

            self.db.execute(
                """
                UPDATE jarvis_security
                SET pin_salt = ?,
                    pin_hash = ?,
                    created_at = ?,
                    auth_epoch = auth_epoch + 1
                WHERE id = 1
                """,
                [salt, pin_hash, self._current_time()],
            )

            # Confirm that the new PIN is actually stored.
            return self.verify_pin(new_pin)

        except Exception:
            return False

    # -----------------------------------------------------
    # LOGIN RATE LIMITING
    # -----------------------------------------------------

    def client_ip_key(self, ip_address):
        if not self.secret_key:
            raise RuntimeError("SECRET_KEY is missing.")

        ip = str(ip_address or "unknown")

        return hmac.new(
            self.secret_key.encode("utf-8"),
            ip.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def login_lock_status(self, ip_address):
        key = self.client_ip_key(ip_address)

        row = self.db.execute(
            """
            SELECT attempts, locked_until
            FROM jarvis_login_attempts
            WHERE ip_key = ?
            """,
            [key],
        ).fetchone()

        if not row:
            return False, 0

        remaining = int(row["locked_until"]) - self._now()

        return remaining > 0, max(0, remaining)

    def record_failed_login(self, ip_address):
        key = self.client_ip_key(ip_address)

        # Keep the read/modify/write operation inside one SQL statement.
        # SQLite/libSQL serializes this UPSERT, preventing lost increments
        # when multiple login requests arrive at the same time.
        now = self._now()
        self.db.execute(
            """
            INSERT INTO jarvis_login_attempts (
                ip_key, attempts, locked_until
            )
            VALUES (?, 1, 0)
            ON CONFLICT(ip_key)
            DO UPDATE SET
                attempts = CASE
                    WHEN jarvis_login_attempts.locked_until > ?
                        THEN jarvis_login_attempts.attempts
                    WHEN jarvis_login_attempts.attempts + 1 >= ?
                        THEN 0
                    ELSE jarvis_login_attempts.attempts + 1
                END,
                locked_until = CASE
                    WHEN jarvis_login_attempts.locked_until > ?
                        THEN jarvis_login_attempts.locked_until
                    WHEN jarvis_login_attempts.attempts + 1 >= ?
                        THEN ?
                    ELSE 0
                END
            """,
            [
                key,
                now,
                self.login_max_attempts,
                now,
                self.login_max_attempts,
                now + self.login_lock_seconds,
            ],
        )

    def clear_login_attempts(self, ip_address):
        key = self.client_ip_key(ip_address)

        self.db.execute(
            """
            DELETE FROM jarvis_login_attempts
            WHERE ip_key = ?
            """,
            [key],
        )

    # -----------------------------------------------------
    # OTP SECURITY
    # -----------------------------------------------------

    def otp_digest(self, code):
        if not self.secret_key:
            raise RuntimeError("SECRET_KEY is missing.")

        return hmac.new(
            self.secret_key.encode("utf-8"),
            code.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def create_and_send_otp(self):
        if self.email_sender is None:
            return False, "Recovery email is not configured."

        now = self._now()
        code = f"{secrets.randbelow(1000000):06d}"
        code_hash = self.otp_digest(code)

        # Enforce resend cooldown in the same statement that stores the new
        # OTP. A read-then-write check lets simultaneous requests bypass it.
        reserved = self.db.execute(
            """
            INSERT INTO jarvis_otp (
                id, code_hash, expires_at, attempts, last_sent_at
            )
            VALUES (1, ?, ?, 0, ?)
            ON CONFLICT(id)
            DO UPDATE SET
                code_hash = excluded.code_hash,
                expires_at = excluded.expires_at,
                attempts = 0,
                last_sent_at = excluded.last_sent_at
            WHERE jarvis_otp.last_sent_at <= ?
            RETURNING id
            """,
            [
                code_hash,
                now + self.otp_expiry_seconds,
                now,
                now - self.otp_resend_seconds,
            ],
        ).fetchone()

        if reserved is None:
            return False, "Please wait before requesting another OTP."

        try:
            self.email_sender(code)
            return True, "OTP email accepted. Check your inbox."

        except Exception as error:
            print(
                "JARVIS recovery email error:",
                type(error).__name__,
            )
            # Do not leave a code usable when delivery failed. The digest
            # guard prevents this cleanup from deleting a newer OTP.
            self.db.execute(
                "DELETE FROM jarvis_otp WHERE id = 1 AND code_hash = ?",
                [code_hash],
            )
            return False, "Email delivery failed. Check email settings."

    def verify_otp_code(self, code):
        if not isinstance(code, str):
            return False

        if not re.fullmatch(r"[0-9]{6}", code):
            return False

        now = self._now()

        row = self.db.execute(
            """
            SELECT code_hash
            FROM jarvis_otp
            WHERE id = 1
              AND expires_at >= ?
              AND attempts < ?
            """,
            [now, self.otp_max_attempts],
        ).fetchone()

        if not row:
            # Remove expired or exhausted codes without affecting a newer OTP.
            self.db.execute(
                """
                DELETE FROM jarvis_otp
                WHERE id = 1
                  AND (expires_at < ? OR attempts >= ?)
                """,
                [now, self.otp_max_attempts],
            )
            return False

        calculated = self.otp_digest(code)

        if not hmac.compare_digest(calculated, row["code_hash"]):
            # Atomic increment: simultaneous wrong guesses cannot overwrite
            # one another's attempt count.
            self.db.execute(
                """
                UPDATE jarvis_otp
                SET attempts = attempts + 1
                WHERE id = 1
                  AND code_hash = ?
                  AND expires_at >= ?
                  AND attempts < ?
                """,
                [row["code_hash"], now, self.otp_max_attempts],
            )
            return False

        # Consume only if the same digest is still active. RETURNING makes
        # success dependent on this request actually deleting the OTP row;
        # concurrent verifications cannot both succeed.
        consumed = self.db.execute(
            """
            DELETE FROM jarvis_otp
            WHERE id = 1
              AND code_hash = ?
              AND expires_at >= ?
              AND attempts < ?
            RETURNING id
            """,
            [calculated, now, self.otp_max_attempts],
        ).fetchone()

        return consumed is not None
