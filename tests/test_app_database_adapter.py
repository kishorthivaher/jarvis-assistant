"""Compatibility tests for the app's centralized Turso adapter."""

import os
import unittest
from unittest.mock import patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-database-adapter-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app

from database import turso


class AppDatabaseAdapterTests(unittest.TestCase):
    def test_env_flag_parses_true_and_false_values_explicitly(self):
        for value in ("1", "true", "YES", "on"):
            with patch.dict(os.environ, {"JARVIS_TEST_FLAG": value}):
                self.assertTrue(jarvis_app.env_flag("JARVIS_TEST_FLAG"))
        for value in ("0", "false", "NO", "off", ""):
            with patch.dict(os.environ, {"JARVIS_TEST_FLAG": value}):
                self.assertFalse(jarvis_app.env_flag("JARVIS_TEST_FLAG"))
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(jarvis_app.env_flag("JARVIS_TEST_FLAG"))
            self.assertTrue(jarvis_app.env_flag("JARVIS_TEST_FLAG", default=True))

    def test_app_uses_canonical_turso_connection_factory(self):
        self.assertIs(jarvis_app.get_db, turso.get_db)

    def test_app_preserves_turso_connection_compatibility_alias(self):
        self.assertIs(jarvis_app.TursoConnection, turso.TursoConnection)

    def test_app_preserves_turso_cursor_compatibility_alias(self):
        self.assertIs(jarvis_app.TursoCursor, turso.TursoCursor)

    def test_app_get_db_returns_canonical_connection(self):
        connection = jarvis_app.get_db()
        self.assertIsInstance(connection, turso.TursoConnection)

    def test_init_db_uses_centralized_connection_and_only_additive_schema(self):
        statements = []

        class RecordingConnection:
            def execute(self, sql, params=None):
                statements.append(" ".join(sql.split()).upper())
                return None

        with patch.object(jarvis_app, "get_db", return_value=RecordingConnection()):
            jarvis_app.init_db()

        schema_statements = [
            statement for statement in statements
            if statement.startswith("CREATE TABLE IF NOT EXISTS")
        ]
        migration_statements = [
            statement for statement in statements
            if statement.startswith("UPDATE CONVERSATIONS SET SESSION_ID =")
        ]

        self.assertGreaterEqual(len(schema_statements), 7)
        self.assertEqual(len(schema_statements) + len(migration_statements), len(statements))
        self.assertEqual(len(migration_statements), 1)
        self.assertTrue(any("JARVIS_AUDIT_LOG" in statement for statement in schema_statements))
        self.assertTrue(any("JARVIS_SESSIONS" in statement for statement in schema_statements))
        for statement in statements:
            self.assertNotIn("DROP TABLE", statement)
            self.assertNotIn("DELETE FROM", statement)
            self.assertNotIn("TRUNCATE", statement)


if __name__ == "__main__":
    unittest.main()
