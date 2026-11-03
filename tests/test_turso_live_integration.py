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
                probe_value TEXT NOT NULL,
                counter INTEGER NOT NULL DEFAULT 0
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

    def test_concurrent_atomic_upserts_preserve_all_increments(self):
        probe_id = uuid.uuid4().hex
        workers = 8

        try:
            self.connection.execute(
                "INSERT INTO jarvis_ci_probe (probe_id, probe_value, counter) VALUES (?, ?, 0)",
                [probe_id, "concurrency-probe"],
            )

            from concurrent.futures import ThreadPoolExecutor

            def increment(_):
                self.connection.execute(
                    """
                    INSERT INTO jarvis_ci_probe (probe_id, probe_value, counter)
                    VALUES (?, ?, 1)
                    ON CONFLICT(probe_id)
                    DO UPDATE SET counter = jarvis_ci_probe.counter + 1
                    """,
                    [probe_id, "concurrency-probe"],
                )

            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(increment, range(workers)))

            row = self.connection.execute(
                "SELECT counter FROM jarvis_ci_probe WHERE probe_id = ?",
                [probe_id],
            ).fetchone()
            self.assertEqual(row["counter"], workers)
        finally:
            self.connection.execute(
                "DELETE FROM jarvis_ci_probe WHERE probe_id = ?",
                [probe_id],
            )


    def test_concurrent_device_command_claim_is_single_winner(self):
        """Two independent Turso requests must not claim the same queued command."""
        import time
        from concurrent.futures import ThreadPoolExecutor

        suffix = uuid.uuid4().hex
        device_id = f"ci-device-{suffix}"
        command_id = f"ci-command-{suffix}"
        now = int(time.time())

        # Dedicated CI probe tables keep this test isolated from JARVIS data.
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jarvis_ci_device_probe (
                device_id TEXT PRIMARY KEY,
                revoked_at INTEGER,
                session_expires_at INTEGER
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jarvis_ci_permission_probe (
                device_id TEXT NOT NULL,
                action TEXT NOT NULL,
                enabled INTEGER NOT NULL,
                PRIMARY KEY (device_id, action)
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jarvis_ci_command_probe (
                command_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                claimed_at INTEGER,
                claim_lease_expires_at INTEGER
            )
            """
        )

        try:
            self.connection.execute(
                "INSERT INTO jarvis_ci_device_probe (device_id) VALUES (?)",
                [device_id],
            )
            self.connection.execute(
                """
                INSERT INTO jarvis_ci_permission_probe (device_id, action, enabled)
                VALUES (?, ?, 1)
                """,
                [device_id, "apps.list"],
            )
            self.connection.execute(
                """
                INSERT INTO jarvis_ci_command_probe
                    (command_id, device_id, action, status, expires_at)
                VALUES (?, ?, ?, 'queued', ?)
                """,
                [command_id, device_id, "apps.list", now + 300],
            )

            claim_sql = """
                UPDATE jarvis_ci_command_probe
                SET status = 'claimed', claimed_at = ?, claim_lease_expires_at = ?
                WHERE command_id = ? AND device_id = ?
                  AND status = 'queued' AND expires_at > ?
                  AND EXISTS (
                      SELECT 1 FROM jarvis_ci_device_probe
                      WHERE device_id = ? AND revoked_at IS NULL
                        AND (session_expires_at IS NULL OR session_expires_at > ?)
                  )
                  AND EXISTS (
                      SELECT 1 FROM jarvis_ci_permission_probe
                      WHERE device_id = ? AND action = ? AND enabled = 1
                  )
                RETURNING command_id
            """

            def attempt_claim(_):
                return self.connection.execute(
                    claim_sql,
                    [
                        now, now + 90, command_id, device_id, now,
                        device_id, now, device_id, "apps.list",
                    ],
                ).fetchone()

            # Each worker makes a separate HTTP request to the isolated Turso DB.
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(attempt_claim, range(2)))

            winners = [row for row in results if row is not None]
            self.assertEqual(len(winners), 1, "exactly one concurrent claimant must win")
            self.assertEqual(winners[0]["command_id"], command_id)

            final_row = self.connection.execute(
                """
                SELECT status, claimed_at, claim_lease_expires_at
                FROM jarvis_ci_command_probe WHERE command_id = ?
                """,
                [command_id],
            ).fetchone()
            self.assertEqual(final_row["status"], "claimed")
            self.assertEqual(final_row["claimed_at"], now)
            self.assertEqual(final_row["claim_lease_expires_at"], now + 90)
        finally:
            self.connection.execute(
                "DELETE FROM jarvis_ci_command_probe WHERE command_id = ?",
                [command_id],
            )
            self.connection.execute(
                "DELETE FROM jarvis_ci_permission_probe WHERE device_id = ?",
                [device_id],
            )
            self.connection.execute(
                "DELETE FROM jarvis_ci_device_probe WHERE device_id = ?",
                [device_id],
            )


    def test_concurrent_command_acknowledgement_is_single_winner(self):
        """Two independent Turso connections cannot complete one claimed command twice."""
        import time
        from concurrent.futures import ThreadPoolExecutor

        suffix = uuid.uuid4().hex
        device_id = f"ci-ack-device-{suffix}"
        command_id = f"ci-ack-command-{suffix}"
        now = int(time.time())

        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jarvis_ci_ack_device_probe (
                device_id TEXT PRIMARY KEY,
                revoked_at INTEGER,
                session_expires_at INTEGER
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jarvis_ci_ack_command_probe (
                command_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                status TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                claim_lease_expires_at INTEGER NOT NULL,
                completed_at INTEGER,
                result_code TEXT,
                result_summary TEXT
            )
            """
        )

        try:
            self.connection.execute(
                "INSERT INTO jarvis_ci_ack_device_probe (device_id) VALUES (?)",
                [device_id],
            )
            self.connection.execute(
                """
                INSERT INTO jarvis_ci_ack_command_probe
                    (command_id, device_id, status, expires_at, claim_lease_expires_at)
                VALUES (?, ?, 'claimed', ?, ?)
                """,
                [command_id, device_id, now + 300, now + 90],
            )

            ack_sql = """
                UPDATE jarvis_ci_ack_command_probe
                SET status = 'completed', completed_at = ?,
                    result_code = 'ok', result_summary = 'completed once'
                WHERE command_id = ? AND device_id = ? AND status = 'claimed'
                  AND expires_at > ? AND claim_lease_expires_at > ?
                  AND EXISTS (
                      SELECT 1 FROM jarvis_ci_ack_device_probe
                      WHERE device_id = ? AND revoked_at IS NULL
                        AND (session_expires_at IS NULL OR session_expires_at > ?)
                  )
                RETURNING command_id
            """

            def attempt_ack(_):
                # Use a fresh HTTP-backed Turso connection per contender.
                connection = TursoConnection(
                    database_url=DATABASE_URL,
                    auth_token=AUTH_TOKEN,
                )
                return connection.execute(
                    ack_sql,
                    [now, command_id, device_id, now, now, device_id, now],
                ).fetchone()

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(attempt_ack, range(2)))

            winners = [row for row in results if row is not None]
            self.assertEqual(
                len(winners), 1,
                "exactly one concurrent acknowledgement must transition claimed to completed",
            )
            self.assertEqual(winners[0]["command_id"], command_id)

            final_row = self.connection.execute(
                """
                SELECT status, completed_at, result_code, result_summary
                FROM jarvis_ci_ack_command_probe WHERE command_id = ?
                """,
                [command_id],
            ).fetchone()
            self.assertEqual(final_row["status"], "completed")
            self.assertEqual(final_row["completed_at"], now)
            self.assertEqual(final_row["result_code"], "ok")
            self.assertEqual(final_row["result_summary"], "completed once")
        finally:
            self.connection.execute(
                "DELETE FROM jarvis_ci_ack_command_probe WHERE command_id = ?",
                [command_id],
            )
            self.connection.execute(
                "DELETE FROM jarvis_ci_ack_device_probe WHERE device_id = ?",
                [device_id],
            )


if __name__ == "__main__":
    unittest.main()
