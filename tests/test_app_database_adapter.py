"""Compatibility tests for the app's centralized Turso adapter."""

import os
import sqlite3
import unittest
from unittest.mock import patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-database-adapter-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app

from database import turso


class DictCursor:
    """Expose SQLite rows with the mapping interface used by TursoCursor."""

    def __init__(self, cursor):
        self.cursor = cursor

    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row is not None else None


class SQLiteTestConnection:
    """Run app startup SQL against an isolated in-memory SQLite database."""

    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=None):
        return DictCursor(self.connection.execute(sql, params or []))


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

        class RecordingCursor:
            def __init__(self, row=None):
                self.row = row

            def fetchone(self):
                return self.row

        class RecordingConnection:
            def __init__(self):
                self.settings = {}

            def execute(self, sql, params=None):
                normalized = " ".join(sql.split()).upper()
                statements.append(normalized)
                if normalized.startswith("SELECT SETTING_VALUE FROM JARVIS_SETTINGS"):
                    return RecordingCursor(
                        {"setting_value": self.settings.get(params[0])}
                        if params[0] in self.settings else None
                    )
                if normalized.startswith("INSERT OR IGNORE INTO JARVIS_SETTINGS"):
                    self.settings.setdefault(params[0], params[1])
                return RecordingCursor()

        connection = RecordingConnection()
        with patch.object(jarvis_app, "get_db", return_value=connection):
            jarvis_app._shared_conversation_id_cache = None
            jarvis_app.init_db()

        schema_statements = [
            statement for statement in statements
            if statement.startswith("CREATE TABLE IF NOT EXISTS")
        ]
        migration_statements = [
            statement for statement in statements
            if statement.startswith("UPDATE CONVERSATIONS SET SESSION_ID =")
        ]

        self.assertGreaterEqual(len(schema_statements), 8)
        self.assertEqual(len(migration_statements), 1)
        self.assertTrue(any("JARVIS_AUDIT_LOG" in statement for statement in schema_statements))
        self.assertTrue(any("JARVIS_SESSIONS" in statement for statement in schema_statements))
        self.assertTrue(any("JARVIS_SETTINGS" in statement for statement in schema_statements))
        self.assertTrue(any("INSERT OR IGNORE INTO JARVIS_SETTINGS" in s for s in statements))
        self.assertTrue(any("SELECT SETTING_VALUE FROM JARVIS_SETTINGS" in s for s in statements))
        allowed_prefixes = (
            "CREATE TABLE IF NOT EXISTS",
            "SELECT SETTING_VALUE FROM JARVIS_SETTINGS",
            "INSERT OR IGNORE INTO JARVIS_SETTINGS",
            "UPDATE CONVERSATIONS SET SESSION_ID =",
            "ALTER TABLE API_USAGE ADD COLUMN RESERVED_COMPLETION_TOKENS",
            "ALTER TABLE JARVIS_SECURITY ADD COLUMN AUTH_EPOCH",
            "ALTER TABLE JARVIS_SESSIONS ADD COLUMN AUTH_EPOCH",
        )
        self.assertTrue(all(s.startswith(allowed_prefixes) for s in statements))
        self.assertFalse(any(
            any(keyword in s for keyword in ("DROP TABLE", "DELETE FROM", "TRUNCATE"))
            for s in statements
        ))
        for statement in statements:
            self.assertNotIn("DROP TABLE", statement)
            self.assertNotIn("DELETE FROM", statement)
            self.assertNotIn("TRUNCATE", statement)

    def test_init_db_preserves_conversation_content_and_reuses_shared_id(self):
        # This test uses only an in-memory SQLite database. It never reads or
        # writes the configured production Turso database.
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.execute("""
            CREATE TABLE conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        connection.executemany(
            """
            INSERT INTO conversations (session_id, role, message, created_at)
            VALUES (?, ?, ?, ?)
            """,
            [
                ("device-one", "user", "Hello JARVIS", "2026-10-30T10:00:00"),
                ("device-one", "assistant", "Hello Boss", "2026-10-30T10:00:01"),
                ("device-two", "user", "Continue our chat", "2026-10-30T11:00:00"),
            ],
        )
        connection.commit()
        adapter = SQLiteTestConnection(connection)

        try:
            with patch.object(jarvis_app, "get_db", return_value=adapter):
                jarvis_app._shared_conversation_id_cache = None
                jarvis_app.init_db()
                first_id = connection.execute(
                    "SELECT setting_value FROM jarvis_settings WHERE setting_key = ?",
                    ("owner_conversation_id",),
                ).fetchone()[0]
                first_rows = [
                    dict(row) for row in connection.execute(
                        "SELECT id, session_id, role, message, created_at "
                        "FROM conversations ORDER BY id"
                    ).fetchall()
                ]

                jarvis_app._shared_conversation_id_cache = None
                jarvis_app.init_db()
                second_id = connection.execute(
                    "SELECT setting_value FROM jarvis_settings WHERE setting_key = ?",
                    ("owner_conversation_id",),
                ).fetchone()[0]
                second_rows = [
                    dict(row) for row in connection.execute(
                        "SELECT id, session_id, role, message, created_at "
                        "FROM conversations ORDER BY id"
                    ).fetchall()
                ]

            self.assertTrue(first_id.startswith("owner-"))
            self.assertEqual(first_id, second_id)
            self.assertEqual(len(first_rows), 3)
            self.assertEqual(first_rows, second_rows)
            self.assertEqual(
                [row["session_id"] for row in first_rows],
                [first_id, first_id, first_id],
            )
            self.assertEqual(
                [
                    (row["role"], row["message"], row["created_at"])
                    for row in first_rows
                ],
                [
                    ("user", "Hello JARVIS", "2026-10-30T10:00:00"),
                    ("assistant", "Hello Boss", "2026-10-30T10:00:01"),
                    ("user", "Continue our chat", "2026-10-30T11:00:00"),
                ],
            )
        finally:
            jarvis_app._shared_conversation_id_cache = None
            connection.close()


if __name__ == "__main__":
    unittest.main()
