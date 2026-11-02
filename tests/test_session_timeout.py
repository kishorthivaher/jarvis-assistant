"""Regression tests for the one-hour server-side inactivity timeout."""

import os
import unittest
from unittest.mock import patch

os.environ["SECRET_KEY"] = "jarvis-session-timeout-test-secret"
os.environ["JARVIS_SKIP_STARTUP"] = "1"
os.environ.pop("TURSO_DATABASE_URL", None)
os.environ.pop("TURSO_AUTH_TOKEN", None)

import app as jarvis


class FakeResult:
    def fetchone(self):
        return {"token_hash": "valid-session-hash"}


class RecordingDatabase:
    def __init__(self):
        self.calls = []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return FakeResult()


class SessionInactivityTests(unittest.TestCase):
    def setUp(self):
        self.database = RecordingDatabase()
        self.get_db = patch.object(jarvis, "get_db", return_value=self.database)
        self.clock = patch.object(jarvis, "unix_time", return_value=2_000_000_000)
        self.get_db.start()
        self.clock.start()
        self.addCleanup(self.get_db.stop)
        self.addCleanup(self.clock.stop)

    def _set_endpoint(self, endpoint, path):
        context = jarvis.app.test_request_context(path)
        context.push()
        self.addCleanup(context.pop)
        request = jarvis.request
        request.url_rule = next(
            rule for rule in jarvis.app.url_map.iter_rules()
            if rule.endpoint == endpoint
        )

    def test_background_reminder_poll_does_not_refresh_activity(self):
        self._set_endpoint("automation_due", "/api/automation/due")

        self.assertTrue(jarvis.is_server_session_valid("opaque-session-token"))

        sql, params = self.database.calls[-1]
        self.assertIn("SELECT sessions.token_hash", sql)
        self.assertNotIn("UPDATE jarvis_sessions", sql)
        self.assertEqual(len(params), 3)
        self.assertEqual(params[-1], 2_000_000_000 - 3600)

    def test_real_authenticated_request_refreshes_activity(self):
        self._set_endpoint("chat", "/chat")

        self.assertTrue(jarvis.is_server_session_valid("opaque-session-token"))

        sql, params = self.database.calls[-1]
        self.assertIn("UPDATE jarvis_sessions", sql)
        self.assertIn("SET last_activity = ?, expires_at = ?", sql)
        self.assertEqual(params[0], 2_000_000_000)
        self.assertEqual(params[1], 2_000_000_000 + 3600)

    def test_database_failure_fails_closed(self):
        self.database.execute = lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("database unavailable")
        )
        self._set_endpoint("automation_due", "/api/automation/due")

        self.assertFalse(jarvis.is_server_session_valid("opaque-session-token"))


if __name__ == "__main__":
    unittest.main()
