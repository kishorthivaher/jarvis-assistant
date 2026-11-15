"""Compatibility tests for the app's centralized Turso adapter."""

import os
import sqlite3
from pathlib import Path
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
            "CREATE TRIGGER IF NOT EXISTS JARVIS_RECOVERY_REVOKE_PREVIOUS_ADMIN",
            "CREATE INDEX IF NOT EXISTS IDX_JARVIS_AUTOMATION_DUE",
            "CREATE INDEX IF NOT EXISTS IDX_JARVIS_AUTOMATION_DELIVERY_DUE",
            "CREATE INDEX IF NOT EXISTS IDX_JARVIS_DEVICES_OWNER",
            "CREATE INDEX IF NOT EXISTS IDX_JARVIS_DEVICE_COMMANDS_CLAIM",
            "CREATE INDEX IF NOT EXISTS IDX_JARVIS_FINANCE_OWNER_DATE",
            "SELECT SETTING_VALUE FROM JARVIS_SETTINGS",
            "INSERT OR IGNORE INTO JARVIS_SETTINGS",
            "UPDATE JARVIS_SESSIONS SET EXPIRES_AT =",
            "UPDATE CONVERSATIONS SET SESSION_ID =",
            "ALTER TABLE API_USAGE ADD COLUMN RESERVED_COMPLETION_TOKENS",
            "ALTER TABLE JARVIS_AUTOMATION_TASKS ADD COLUMN COMPLETED_AT",
            "ALTER TABLE JARVIS_SECURITY ADD COLUMN AUTH_EPOCH",
            "ALTER TABLE JARVIS_SESSIONS ADD COLUMN AUTH_EPOCH",
            "ALTER TABLE JARVIS_DEVICE_COMMANDS ADD COLUMN CLAIM_LEASE_EXPIRES_AT",
            "ALTER TABLE JARVIS_DEVICE_PAIRINGS ADD COLUMN SESSION_TYPE",
            "ALTER TABLE JARVIS_DEVICE_PAIRINGS ADD COLUMN SESSION_EXPIRES_AT",
            "ALTER TABLE JARVIS_DEVICE_PAIRINGS ADD COLUMN TARGET_PLATFORM",
            "ALTER TABLE JARVIS_DEVICES ADD COLUMN SESSION_TYPE",
            "ALTER TABLE JARVIS_DEVICES ADD COLUMN SESSION_EXPIRES_AT",
            "ALTER TABLE JARVIS_DEVICES ADD COLUMN IS_OWNER_DEVICE",
        )
        unexpected_statements = [
            statement for statement in statements
            if not statement.startswith(allowed_prefixes)
        ]
        self.assertEqual(unexpected_statements, [])
        # Reject destructive top-level startup statements. The recovery trigger
        # intentionally contains one narrowly scoped DELETE that removes only
        # the former Admin's device metadata after a verified ownership change.
        destructive_prefixes = ("DROP TABLE", "DELETE FROM", "TRUNCATE")
        self.assertFalse(any(
            statement.startswith(destructive_prefixes)
            for statement in statements
        ))
        recovery_trigger = next(
            statement for statement in statements
            if statement.startswith(
                "CREATE TRIGGER IF NOT EXISTS JARVIS_RECOVERY_REVOKE_PREVIOUS_ADMIN"
            )
        )
        self.assertIn(
            "DELETE FROM JARVIS_SESSION_METADATA WHERE TOKEN_HASH = OLD.TOKEN_HASH",
            recovery_trigger,
        )
        self.assertIn(
            "R.PREVIOUS_ADMIN_TOKEN_HASH = OLD.TOKEN_HASH",
            recovery_trigger,
        )
        self.assertIn(
            "R.TARGET_TOKEN_HASH = NEW.TOKEN_HASH",
            recovery_trigger,
        )

    def test_init_db_migrates_legacy_tables_without_losing_rows(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            CREATE TABLE conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE api_usage (
                usage_date TEXT PRIMARY KEY,
                requests INTEGER NOT NULL DEFAULT 0,
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                total_tokens INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE jarvis_security (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                pin_salt TEXT NOT NULL,
                pin_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE jarvis_sessions (
                token_hash TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                revoked_at INTEGER
            );
            INSERT INTO conversations (
                session_id, role, message, created_at
            ) VALUES (
                'old-device', 'user', 'Legacy conversation survives',
                '2026-10-30T12:00:00'
            );
            INSERT INTO api_usage (
                usage_date, requests, prompt_tokens,
                completion_tokens, total_tokens
            ) VALUES ('2026-10-31', 4, 100, 200, 300);
            INSERT INTO jarvis_security (
                id, pin_salt, pin_hash, created_at
            ) VALUES (1, 'legacy-salt', 'legacy-hash', '2026-10-01');
            INSERT INTO jarvis_sessions (
                token_hash, session_id, created_at, expires_at, revoked_at
            ) VALUES ('legacy-session-hash', 'old-device', 100, 9999999999, NULL);
        """)
        connection.commit()
        adapter = SQLiteTestConnection(connection)

        try:
            with patch.object(jarvis_app, "get_db", return_value=adapter):
                jarvis_app._shared_conversation_id_cache = None
                jarvis_app.init_db()
                # A second startup must treat the already-applied ALTERs as
                # idempotent rather than failing or modifying stored rows.
                jarvis_app._shared_conversation_id_cache = None
                jarvis_app.init_db()

            usage = dict(connection.execute(
                "SELECT * FROM api_usage WHERE usage_date = '2026-10-31'"
            ).fetchone())
            security = dict(connection.execute(
                "SELECT * FROM jarvis_security WHERE id = 1"
            ).fetchone())
            session_row = dict(connection.execute(
                "SELECT * FROM jarvis_sessions WHERE token_hash = ?",
                ("legacy-session-hash",),
            ).fetchone())
            conversation = dict(connection.execute(
                "SELECT * FROM conversations WHERE id = 1"
            ).fetchone())

            self.assertEqual(usage["requests"], 4)
            self.assertEqual(usage["total_tokens"], 300)
            self.assertEqual(usage["reserved_completion_tokens"], 0)
            self.assertEqual(security["pin_hash"], "legacy-hash")
            self.assertEqual(security["auth_epoch"], 1)
            self.assertEqual(session_row["session_id"], "old-device")
            self.assertEqual(session_row["auth_epoch"], 1)
            self.assertEqual(
                conversation["message"], "Legacy conversation survives"
            )
        finally:
            connection.close()

    def test_recovery_trigger_revokes_only_for_matching_unexpired_otp(self):
        def build_database():
            connection = sqlite3.connect(":memory:")
            connection.row_factory = sqlite3.Row
            adapter = SQLiteTestConnection(connection)
            with patch.object(jarvis_app, "get_db", return_value=adapter):
                jarvis_app._shared_conversation_id_cache = None
                jarvis_app.init_db()
            return connection, adapter

        # A matching, unexpired recovery record revokes the former Admin
        # session and removes only that device's metadata atomically.
        connection, adapter = build_database()
        try:
            connection.executemany(
                """INSERT INTO jarvis_sessions
                   (token_hash, session_id, created_at, expires_at, revoked_at, auth_epoch)
                   VALUES (?, ?, 100, 9999999999, NULL, 1)""",
                [("old-admin-hash", "old-admin"), ("new-admin-hash", "new-admin")],
            )
            connection.execute(
                """INSERT INTO jarvis_session_metadata
                   (token_hash, device_name, platform, user_agent, last_active_at)
                   VALUES ('old-admin-hash', 'Old laptop', 'Windows', 'test', 100)"""
            )
            connection.execute(
                "INSERT INTO jarvis_session_admin (id, token_hash, assigned_at) VALUES (1, ?, 100)",
                ("old-admin-hash",),
            )
            connection.execute(
                """INSERT INTO jarvis_admin_recovery_otp
                   (id, code_hash, target_token_hash, previous_admin_token_hash,
                    expires_at, attempts, last_sent_at)
                   VALUES (1, 'otp-hash', 'new-admin-hash', 'old-admin-hash', 200, 0, 100)"""
            )
            connection.execute(
                "UPDATE jarvis_session_admin SET token_hash=?, assigned_at=? WHERE id=1",
                ("new-admin-hash", 150),
            )
            old_session = connection.execute(
                "SELECT revoked_at FROM jarvis_sessions WHERE token_hash='old-admin-hash'"
            ).fetchone()
            old_metadata = connection.execute(
                "SELECT 1 FROM jarvis_session_metadata WHERE token_hash='old-admin-hash'"
            ).fetchone()
            new_session = connection.execute(
                "SELECT revoked_at FROM jarvis_sessions WHERE token_hash='new-admin-hash'"
            ).fetchone()
            self.assertEqual(old_session["revoked_at"], 150)
            self.assertIsNone(old_metadata)
            self.assertIsNone(new_session["revoked_at"])
        finally:
            connection.close()

        # An expired recovery record must not trigger former-Admin revocation.
        connection, adapter = build_database()
        try:
            connection.executemany(
                """INSERT INTO jarvis_sessions
                   (token_hash, session_id, created_at, expires_at, revoked_at, auth_epoch)
                   VALUES (?, ?, 100, 9999999999, NULL, 1)""",
                [("old-admin-hash", "old-admin"), ("new-admin-hash", "new-admin")],
            )
            connection.execute(
                """INSERT INTO jarvis_session_metadata
                   (token_hash, device_name, platform, user_agent, last_active_at)
                   VALUES ('old-admin-hash', 'Old laptop', 'Windows', 'test', 100)"""
            )
            connection.execute(
                "INSERT INTO jarvis_session_admin (id, token_hash, assigned_at) VALUES (1, ?, 100)",
                ("old-admin-hash",),
            )
            connection.execute(
                """INSERT INTO jarvis_admin_recovery_otp
                   (id, code_hash, target_token_hash, previous_admin_token_hash,
                    expires_at, attempts, last_sent_at)
                   VALUES (1, 'otp-hash', 'new-admin-hash', 'old-admin-hash', 120, 0, 100)"""
            )
            connection.execute(
                "UPDATE jarvis_session_admin SET token_hash=?, assigned_at=? WHERE id=1",
                ("new-admin-hash", 150),
            )
            old_session = connection.execute(
                "SELECT revoked_at FROM jarvis_sessions WHERE token_hash='old-admin-hash'"
            ).fetchone()
            old_metadata = connection.execute(
                "SELECT 1 FROM jarvis_session_metadata WHERE token_hash='old-admin-hash'"
            ).fetchone()
            self.assertIsNone(old_session["revoked_at"])
            self.assertIsNotNone(old_metadata)
        finally:
            jarvis_app._shared_conversation_id_cache = None
            connection.close()

    def test_render_deployment_timeout_exceeds_upstream_timeout(self):
        render_config = Path("render.yaml").read_text(encoding="utf-8")
        self.assertIn("--timeout 75", render_config)
        self.assertIn("--workers 1", render_config)
        self.assertIn("--threads 4", render_config)
        self.assertIn("healthCheckPath: /health", render_config)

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
