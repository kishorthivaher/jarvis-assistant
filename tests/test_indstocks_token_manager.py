"""Tests for encrypted, cross-worker INDstocks token coordination."""
import base64
import os
import sqlite3
import tempfile
import unittest

from trading.brokers.indstocks_token_manager import (
    INDstocksTokenManager,
    TokenLeaseLost,
    TokenManagerError,
    TokenRefreshInProgress,
)


class SQLiteCursor:
    def __init__(self, rows):
        self.rows = [dict(row) for row in rows]

    def fetchone(self):
        return self.rows[0] if self.rows else None


class SQLiteDB:
    def __init__(self, path):
        self.path = path

    def execute(self, sql, params=None):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            cursor = connection.execute(sql, params or [])
            rows = cursor.fetchall() if cursor.description else []
            connection.commit()
            return SQLiteCursor(rows)
        finally:
            connection.close()


class INDstocksTokenManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = SQLiteDB(os.path.join(self.temp.name, "tokens.sqlite3"))
        self.db.execute("""
            CREATE TABLE jarvis_broker_tokens (
                broker TEXT PRIMARY KEY,
                token_ciphertext TEXT NOT NULL,
                token_nonce TEXT NOT NULL,
                generated_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
        """)
        self.db.execute("""
            CREATE TABLE jarvis_broker_token_locks (
                broker TEXT PRIMARY KEY,
                lock_token TEXT NOT NULL,
                lease_until INTEGER NOT NULL,
                last_attempt_at INTEGER NOT NULL DEFAULT 0
            )
        """)
        self.now = 1_800_000_000
        self.key = base64.urlsafe_b64encode(b"K" * 32).decode("ascii")
        self.calls = []

    def tearDown(self):
        self.temp.cleanup()

    def generator(self, **kwargs):
        self.calls.append(kwargs)
        return {
            "token": "private-issued-token",
            "generated_at": self.now,
            "expires_at": self.now + 86400,
        }

    def manager(self, **kwargs):
        options = {
            "encryption_key": self.key,
            "client_id": "client",
            "mpin": "1234",
            "totp_secret": "BASE32SECRET",
            "generator": self.generator,
            "clock": lambda: self.now,
        }
        options.update(kwargs)
        return INDstocksTokenManager(self.db, **options)

    def test_generates_once_and_reuses_encrypted_shared_token(self):
        first = self.manager()
        second_worker = self.manager()
        self.assertEqual(first.get_access_token(), "private-issued-token")
        self.assertEqual(second_worker.get_access_token(), "private-issued-token")
        self.assertEqual(len(self.calls), 1)

        stored = self.db.execute(
            "SELECT token_ciphertext FROM jarvis_broker_tokens WHERE broker = 'indstocks'"
        ).fetchone()["token_ciphertext"]
        self.assertNotIn("private-issued-token", stored)

    def test_rejected_token_is_invalidated_only_when_it_matches_cache(self):
        manager = self.manager()
        self.assertEqual(manager.get_access_token(), "private-issued-token")

        self.assertFalse(manager.invalidate_access_token("different-token"))
        still_cached = self.db.execute(
            "SELECT broker FROM jarvis_broker_tokens WHERE broker = 'indstocks'"
        ).fetchone()
        self.assertIsNotNone(still_cached)

        self.assertTrue(manager.invalidate_access_token("private-issued-token"))
        removed = self.db.execute(
            "SELECT broker FROM jarvis_broker_tokens WHERE broker = 'indstocks'"
        ).fetchone()
        self.assertIsNone(removed)
        self.assertFalse(manager.invalidate_access_token("private-issued-token"))

    def test_rejected_token_allows_immediate_single_replacement(self):
        issued = ["first-private-token", "replacement-private-token"]

        def rotating_generator(**kwargs):
            self.calls.append(kwargs)
            token = issued.pop(0)
            return {
                "token": token,
                "generated_at": self.now,
                "expires_at": self.now + 86400,
            }

        manager = self.manager(generator=rotating_generator)
        self.assertEqual(manager.get_access_token(), "first-private-token")
        self.assertTrue(manager.invalidate_access_token("first-private-token"))

        # The exact rejected token clears the ordinary generation cooldown,
        # so one replacement can be generated immediately.
        self.assertEqual(manager.get_access_token(), "replacement-private-token")
        self.assertEqual(len(self.calls), 2)

    def test_delayed_rejection_of_old_token_preserves_newer_cached_token(self):
        manager = self.manager()
        self.assertEqual(manager.get_access_token(), "private-issued-token")
        self.assertTrue(manager.invalidate_access_token("private-issued-token"))

        replacement = self.manager(
            generator=lambda **kwargs: {
                "token": "newer-private-token",
                "generated_at": self.now,
                "expires_at": self.now + 86400,
            }
        )
        self.assertEqual(replacement.get_access_token(), "newer-private-token")

        # A delayed 401 from a request using the old token must not erase
        # the replacement or reset its provider cooldown.
        self.assertFalse(manager.invalidate_access_token("private-issued-token"))
        self.assertEqual(replacement.get_access_token(), "newer-private-token")
        self.now += 1
        self.assertEqual(self.manager().get_access_token(), "newer-private-token")

    def test_distributed_lease_prevents_second_worker_generation(self):
        self.db.execute("""
            INSERT INTO jarvis_broker_token_locks
            (broker, lock_token, lease_until, last_attempt_at)
            VALUES ('indstocks', 'other-worker', ?, ?)
        """, [self.now + 45, self.now - 100])
        with self.assertRaises(TokenRefreshInProgress):
            self.manager().get_access_token()
        self.assertEqual(self.calls, [])

    def test_stale_worker_cannot_release_new_workers_lease(self):
        current_lock_token = "new-worker-lock"
        self.db.execute(
            """
            INSERT INTO jarvis_broker_token_locks
            (broker, lock_token, lease_until, last_attempt_at)
            VALUES ('indstocks', ?, ?, ?)
            """,
            [current_lock_token, self.now + 90, self.now],
        )

        self.manager()._release_refresh_lease("stale-worker-lock")

        lock = self.db.execute(
            "SELECT lock_token, lease_until FROM jarvis_broker_token_locks "
            "WHERE broker = 'indstocks'"
        ).fetchone()
        self.assertEqual(lock["lock_token"], current_lock_token)
        self.assertEqual(lock["lease_until"], self.now + 90)

    def test_provider_cooldown_is_shared_after_lease_release(self):
        self.db.execute("""
            INSERT INTO jarvis_broker_token_locks
            (broker, lock_token, lease_until, last_attempt_at)
            VALUES ('indstocks', 'previous-worker', 0, ?)
        """, [self.now - 20])
        with self.assertRaises(TokenRefreshInProgress):
            self.manager().get_access_token()
        self.assertEqual(self.calls, [])

    def test_expired_token_is_renewed_after_provider_cooldown(self):
        manager = self.manager()
        self.assertEqual(manager.get_access_token(), "private-issued-token")
        self.now += 86400
        self.assertEqual(manager.get_access_token(), "private-issued-token")
        self.assertEqual(len(self.calls), 2)
        stored = self.db.execute(
            "SELECT generated_at, expires_at FROM jarvis_broker_tokens WHERE broker = 'indstocks'"
        ).fetchone()
        self.assertEqual(stored["generated_at"], self.now)
        self.assertEqual(stored["expires_at"], self.now + 86400)

    def test_token_is_reused_one_second_above_refresh_boundary(self):
        manager = self.manager()
        self.assertEqual(manager.get_access_token(), "private-issued-token")
        self.now += 86400 - 301

        self.assertEqual(manager.get_access_token(), "private-issued-token")
        self.assertEqual(len(self.calls), 1)

    def test_token_is_refreshed_at_exact_refresh_boundary(self):
        manager = self.manager()
        self.assertEqual(manager.get_access_token(), "private-issued-token")
        self.now += 86400 - 300

        self.assertEqual(manager.get_access_token(), "private-issued-token")
        self.assertEqual(len(self.calls), 2)

    def test_future_generated_at_timestamp_is_rejected(self):
        manager = self.manager(
            generator=lambda **kwargs: {
                "token": "future-issued-token",
                "generated_at": self.now + 1,
                "expires_at": self.now + 1 + 86400,
            }
        )
        with self.assertRaises(TokenManagerError) as raised:
            manager.get_access_token()

        self.assertIn("invalid token metadata", str(raised.exception).lower())
        stored = self.db.execute(
            "SELECT broker FROM jarvis_broker_tokens WHERE broker = 'indstocks'"
        ).fetchone()
        self.assertIsNone(stored)

    def test_slow_refresh_cannot_publish_token_inside_refresh_window(self):
        def slow_near_expiry_generator(**kwargs):
            self.calls.append(kwargs)
            generated_at = self.now - 86080
            self.now += 31
            return {
                "token": "near-expiry-private-token",
                "generated_at": generated_at,
                "expires_at": generated_at + 86400,
            }

        manager = self.manager(
            generator=slow_near_expiry_generator,
            lease_seconds=60,
        )
        with self.assertRaises(TokenManagerError) as raised:
            manager.get_access_token()

        self.assertIn("invalid token metadata", str(raised.exception).lower())
        stored = self.db.execute(
            "SELECT broker FROM jarvis_broker_tokens WHERE broker = 'indstocks'"
        ).fetchone()
        self.assertIsNone(stored)
        self.assertEqual(len(self.calls), 1)

    def test_expired_lease_cannot_publish_slow_refresh_result(self):
        def slow_generator(**kwargs):
            self.calls.append(kwargs)
            self.now += 31
            return {
                "token": "late-private-token",
                "generated_at": self.now,
                "expires_at": self.now + 86400,
            }

        attempt_started_at = self.now
        manager = self.manager(generator=slow_generator, lease_seconds=30)
        with self.assertRaises(TokenLeaseLost):
            manager.get_access_token()

        stored = self.db.execute(
            "SELECT broker FROM jarvis_broker_tokens WHERE broker = 'indstocks'"
        ).fetchone()
        self.assertIsNone(stored)
        lock = self.db.execute(
            "SELECT lease_until, last_attempt_at FROM jarvis_broker_token_locks "
            "WHERE broker = 'indstocks'"
        ).fetchone()
        self.assertEqual(lock["lease_until"], 0)
        self.assertEqual(lock["last_attempt_at"], attempt_started_at)
        self.assertEqual(len(self.calls), 1)

    def test_invalid_encryption_key_is_rejected(self):
        with self.assertRaises(TokenManagerError):
            self.manager(encryption_key="not-base64")

    def test_generator_failure_can_retry_after_shared_cooldown(self):
        attempts = {"count": 0}

        def flaky_generator(**kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("temporary provider outage")
            return {
                "token": "recovered-private-token",
                "generated_at": self.now,
                "expires_at": self.now + 86400,
            }

        manager = self.manager(generator=flaky_generator)
        with self.assertRaises(TokenManagerError):
            manager.get_access_token()

        # The shared cooldown prevents an immediate second provider request.
        with self.assertRaises(TokenRefreshInProgress):
            manager.get_access_token()
        self.assertEqual(attempts["count"], 1)

        self.now += 61
        self.assertEqual(manager.get_access_token(), "recovered-private-token")
        self.assertEqual(attempts["count"], 2)

    def test_generator_failure_releases_lease_but_preserves_cooldown(self):
        def failing_generator(**kwargs):
            raise RuntimeError("provider rejected TOTP")
        manager = INDstocksTokenManager(
            self.db,
            encryption_key=self.key,
            client_id="client",
            mpin="1234",
            totp_secret="BASE32SECRET",
            generator=failing_generator,
            clock=lambda: self.now,
        )
        with self.assertRaises(TokenManagerError) as raised:
            manager.get_access_token()
        self.assertIn("Check broker authentication settings", str(raised.exception))
        self.assertNotIn("provider rejected TOTP", str(raised.exception))
        lock = self.db.execute("""
            SELECT lease_until, last_attempt_at
            FROM jarvis_broker_token_locks WHERE broker = 'indstocks'
        """).fetchone()
        self.assertEqual(lock["lease_until"], 0)
        self.assertEqual(lock["last_attempt_at"], self.now)
        with self.assertRaises(TokenRefreshInProgress):
            manager.get_access_token()


if __name__ == "__main__":
    unittest.main()
