"""Compatibility tests for app conversation-history wrappers."""

import os
import unittest
from unittest.mock import patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-history-adapter-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class FakeHistoryDB:
    def __init__(self):
        self.calls = []
        self.messages = [
            {"role": "assistant", "content": "Second"},
            {"role": "user", "content": "First"},
        ]

    def execute(self, sql, params=None):
        normalized = " ".join(sql.split())
        self.calls.append((normalized, params))

        class Result:
            def __init__(self, rows=None):
                self.rows = rows or []

            def fetchall(self):
                return self.rows

        if normalized.startswith("PRAGMA table_info(conversations)"):
            return Result([
                {"name": "id"},
                {"name": "session_id"},
                {"name": "role"},
                {"name": "message"},
                {"name": "created_at"},
            ])

        if normalized.startswith("SELECT role, message AS content"):
            return Result(self.messages)

        return Result()


class AppHistoryAdapterTests(unittest.TestCase):
    def test_get_history_returns_legacy_role_content_shape_in_order(self):
        db = FakeHistoryDB()
        with patch.object(jarvis_app, "get_db", return_value=db):
            history = jarvis_app.get_history("session-1")

        self.assertEqual(history, [
            {"role": "user", "content": "First"},
            {"role": "assistant", "content": "Second"},
        ])

    def test_get_history_uses_twenty_message_limit(self):
        db = FakeHistoryDB()
        with patch.object(jarvis_app, "get_db", return_value=db):
            jarvis_app.get_history("session-1")

        select_call = next(
            call for call in db.calls
            if call[0].startswith("SELECT role, message AS content")
        )
        self.assertEqual(select_call[1], ["session-1", 20])

    def test_save_message_uses_module_and_keeps_legacy_pruning(self):
        db = FakeHistoryDB()
        with patch.object(jarvis_app, "get_db", return_value=db):
            jarvis_app.save_message("session-1", "user", "Hello")

        insert_call = next(
            call for call in db.calls
            if call[0].startswith("INSERT INTO conversations")
        )
        prune_call = next(
            call for call in db.calls
            if call[0].startswith("DELETE FROM conversations")
        )
        self.assertEqual(insert_call[1][0:3], ["session-1", "user", "Hello"])
        self.assertIn("LIMIT 20", prune_call[0])
        self.assertEqual(prune_call[1], ("session-1", "session-1"))

    def test_get_history_handles_database_failure_safely(self):
        with patch.object(
            jarvis_app, "get_db", side_effect=RuntimeError("offline")
        ):
            self.assertEqual(jarvis_app.get_history("session-1"), [])


if __name__ == "__main__":
    unittest.main()
