"""Opt-in integration checks against an isolated, non-production Turso database.

Set TURSO_TEST_DATABASE_URL and TURSO_TEST_AUTH_TOKEN to enable these tests.
The probe table is additive and each run only deletes the uniquely keyed row it
created. Never point these variables at the production JARVIS database.
"""

import os
import unittest
import uuid

from database.turso import TursoConnection


DATABASE_URL = os.environ.get("TURSO_TEST_DATABASE_URL", "")
AUTH_TOKEN = os.environ.get("TURSO_TEST_AUTH_TOKEN", "")


@unittest.skipUnless(
    DATABASE_URL and AUTH_TOKEN,
    "Non-production Turso test credentials are not configured.",
)
class TursoLiveIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.connection = TursoConnection(
            database_url=DATABASE_URL,
            auth_token=AUTH_TOKEN,
        )
        cls.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jarvis_ci_probe (
                probe_id TEXT PRIMARY KEY,
                probe_value TEXT NOT NULL
            )
            """
        )

    def test_parameterized_insert_read_and_cleanup(self):
        probe_id = uuid.uuid4().hex
        probe_value = "jarvis-turso-integration"

        try:
            self.connection.execute(
                "INSERT INTO jarvis_ci_probe (probe_id, probe_value) VALUES (?, ?)",
                [probe_id, probe_value],
            )

            row = self.connection.execute(
                "SELECT probe_id, probe_value FROM jarvis_ci_probe WHERE probe_id = ?",
                [probe_id],
            ).fetchone()

            self.assertIsNotNone(row)
            self.assertEqual(row["probe_id"], probe_id)
            self.assertEqual(row["probe_value"], probe_value)
        finally:
            self.connection.execute(
                "DELETE FROM jarvis_ci_probe WHERE probe_id = ?",
                [probe_id],
            )

            remaining = self.connection.execute(
                "SELECT probe_id FROM jarvis_ci_probe WHERE probe_id = ?",
                [probe_id],
            ).fetchone()
            self.assertIsNone(remaining)


if __name__ == "__main__":
    unittest.main()
