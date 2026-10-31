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
    def test_app_uses_canonical_turso_connection_factory(self):
        self.assertIs(jarvis_app.get_db, turso.get_db)

    def test_app_preserves_turso_connection_compatibility_alias(self):
        self.assertIs(jarvis_app.TursoConnection, turso.TursoConnection)

    def test_app_preserves_turso_cursor_compatibility_alias(self):
        self.assertIs(jarvis_app.TursoCursor, turso.TursoCursor)

    def test_app_get_db_returns_canonical_connection(self):
        connection = jarvis_app.get_db()
        self.assertIsInstance(connection, turso.TursoConnection)


if __name__ == "__main__":
    unittest.main()
