"""Regression tests for the one-hour server-side PIN session idle timeout."""

import os
import sqlite3
import unittest
from unittest.mock import patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-idle-timeout-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class SessionIdleTimeoutTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("""
            CREATE TABLE jarvis_security (
                id INTEGER PRIMARY KEY,
                auth_epoch INTEGER NOT NULL
            )
        """)
        self.db.execute(
            "INSERT INTO jarvis_security (id, auth_epoch) VALUES (1, 7)"
        )
        self.db.execute("""
            CREATE TABLE jarvis_sessions (
                token_hash TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                last_activity INTEGER,
                revoked_at INTEGER,
                auth_epoch INTEGER NOT NULL
            )
        """)
        self.token = "idle-timeout-test-session-token"
        self.token_hash = jarvis_app._session_token_hash(self.token)

    def tearDown(self):
        self.db.close()

    def insert_session(self, *, last_activity=1000, expires_at=99999, revoked_at=None):
        self.db.execute("""
            INSERT INTO jarvis_sessions (
                token_hash, session_id, created_at, expires_at,
                last_activity, revoked_at, auth_epoch
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            self.token_hash, "idle-timeout-session", 1000,
            expires_at, last_activity, revoked_at, 7,
        ))
        self.db.commit()

    def validate_at(self, now):
        with (
            patch.object(jarvis_app, "get_db", return_value=self.db),
            patch.object(jarvis_app, "unix_time", return_value=now),
        ):
            return jarvis_app.is_server_session_valid(self.token)

    def test_session_is_valid_one_second_before_one_hour_idle_boundary(self):
        self.insert_session(last_activity=1000)
        self.assertTrue(self.validate_at(4599))
        row = self.db.execute(
            "SELECT last_activity, expires_at FROM jarvis_sessions"
        ).fetchone()
        self.assertEqual(row["last_activity"], 4599)
        self.assertEqual(row["expires_at"], 8199)

    def test_session_expires_at_exactly_one_hour_of_inactivity(self):
        self.insert_session(last_activity=1000)
        self.assertFalse(self.validate_at(4600))

    def test_session_remains_expired_after_one_hour_of_inactivity(self):
        self.insert_session(last_activity=1000)
        self.assertFalse(self.validate_at(4601))

    def test_background_automation_poll_does_not_extend_user_idle_timeout(self):
        self.insert_session(last_activity=1000)
        with jarvis_app.app.test_request_context("/api/automation/due"):
            request = jarvis_app.request._get_current_object()
            request.url_rule = next(
                rule for rule in jarvis_app.app.url_map.iter_rules()
                if rule.endpoint == "automation_due"
            )
            with (
                patch.object(jarvis_app, "get_db", return_value=self.db),
                patch.object(jarvis_app, "unix_time", return_value=4599),
            ):
                self.assertTrue(jarvis_app.is_server_session_valid(self.token))
        row = self.db.execute(
            "SELECT last_activity FROM jarvis_sessions"
        ).fetchone()
        self.assertEqual(row["last_activity"], 1000)

    def test_absolute_session_expiry_and_revocation_still_apply(self):
        self.insert_session(last_activity=4590, expires_at=4595)
        self.assertFalse(self.validate_at(4595))

        self.db.execute("DELETE FROM jarvis_sessions")
        self.insert_session(last_activity=4590, revoked_at=4500)
        self.assertFalse(self.validate_at(4595))

    def test_pin_auth_epoch_change_invalidates_existing_session(self):
        self.insert_session(last_activity=4590)
        self.db.execute(
            "UPDATE jarvis_security SET auth_epoch = 8 WHERE id = 1"
        )
        self.db.commit()
        self.assertFalse(self.validate_at(4595))

    def test_database_validation_error_fails_closed(self):
        with (
            patch.object(
                jarvis_app, "get_db",
                side_effect=sqlite3.OperationalError("database unavailable"),
            ),
            patch.object(jarvis_app, "unix_time", return_value=4595),
        ):
            self.assertFalse(
                jarvis_app.is_server_session_valid(self.token)
            )


if __name__ == "__main__":
    unittest.main()
