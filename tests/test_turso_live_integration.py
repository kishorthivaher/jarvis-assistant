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


    def test_concurrent_device_token_rotation_begin_has_one_nonce_winner(self):
        """Different nonces cannot replace one another during a live rotation."""
        import time
        from concurrent.futures import ThreadPoolExecutor

        suffix = uuid.uuid4().hex
        device_id = f"ci-rotation-device-{suffix}"
        old_hash = f"old-{suffix}"
        now = int(time.time())
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jarvis_ci_rotation_probe (
                device_id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL,
                credential_expires_at INTEGER,
                session_expires_at INTEGER,
                revoked_at INTEGER,
                pending_rotation_nonce_hash TEXT,
                pending_rotation_token_hash TEXT,
                pending_rotation_expires_at INTEGER
            )
            """
        )
        self.connection.execute(
            """
            INSERT INTO jarvis_ci_rotation_probe
                (device_id, token_hash, credential_expires_at)
            VALUES (?, ?, ?)
            """,
            [device_id, old_hash, now + 86400],
        )

        begin_sql = """
            UPDATE jarvis_ci_rotation_probe
            SET pending_rotation_nonce_hash = ?,
                pending_rotation_token_hash = ?,
                pending_rotation_expires_at = CASE
                    WHEN pending_rotation_nonce_hash = ?
                     AND pending_rotation_expires_at > ?
                    THEN pending_rotation_expires_at
                    ELSE ?
                END
            WHERE device_id = ? AND token_hash = ? AND revoked_at IS NULL
              AND (session_expires_at IS NULL OR session_expires_at > ?)
              AND (credential_expires_at IS NULL OR credential_expires_at > ?)
              AND (
                  pending_rotation_expires_at IS NULL
                  OR pending_rotation_expires_at <= ?
                  OR pending_rotation_nonce_hash = ?
              )
            RETURNING device_id, pending_rotation_expires_at
        """
        contenders = [
            (f"nonce-a-{suffix}", f"replacement-a-{suffix}"),
            (f"nonce-b-{suffix}", f"replacement-b-{suffix}"),
        ]

        def attempt(values):
            nonce_hash, replacement_hash = values
            connection = TursoConnection(
                database_url=DATABASE_URL,
                auth_token=AUTH_TOKEN,
            )
            return connection.execute(
                begin_sql,
                [
                    nonce_hash, replacement_hash, nonce_hash, now,
                    now + 900, device_id, old_hash, now, now, now, nonce_hash,
                ],
            ).fetchone()

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(attempt, contenders))
            winners = [index for index, row in enumerate(results) if row is not None]
            self.assertEqual(len(winners), 1, "only one distinct nonce may reserve rotation")
            stored = self.connection.execute(
                """
                SELECT pending_rotation_nonce_hash, pending_rotation_token_hash
                FROM jarvis_ci_rotation_probe WHERE device_id = ?
                """,
                [device_id],
            ).fetchone()
            self.assertEqual(stored["pending_rotation_nonce_hash"], contenders[winners[0]][0])
            self.assertEqual(stored["pending_rotation_token_hash"], contenders[winners[0]][1])
        finally:
            self.connection.execute(
                "DELETE FROM jarvis_ci_rotation_probe WHERE device_id = ?",
                [device_id],
            )

    def test_device_token_rotation_confirm_is_idempotent_and_rejects_old_token(self):
        """Promotion is single-use; retries with the new token are recognized."""
        import time
        from concurrent.futures import ThreadPoolExecutor

        suffix = uuid.uuid4().hex
        device_id = f"ci-rotation-confirm-{suffix}"
        old_hash = f"old-{suffix}"
        replacement_hash = f"replacement-{suffix}"
        now = int(time.time())
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jarvis_ci_rotation_probe (
                device_id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL,
                credential_expires_at INTEGER,
                session_expires_at INTEGER,
                revoked_at INTEGER,
                pending_rotation_nonce_hash TEXT,
                pending_rotation_token_hash TEXT,
                pending_rotation_expires_at INTEGER
            )
            """
        )
        self.connection.execute(
            """
            INSERT INTO jarvis_ci_rotation_probe (
                device_id, token_hash, pending_rotation_token_hash,
                pending_rotation_expires_at
            ) VALUES (?, ?, ?, ?)
            """,
            [device_id, old_hash, replacement_hash, now + 900],
        )

        confirm_sql = """
            UPDATE jarvis_ci_rotation_probe
            SET token_hash = pending_rotation_token_hash,
                credential_expires_at = ?,
                pending_rotation_nonce_hash = NULL,
                pending_rotation_token_hash = NULL,
                pending_rotation_expires_at = NULL
            WHERE device_id = ? AND pending_rotation_token_hash = ?
              AND pending_rotation_expires_at > ? AND revoked_at IS NULL
              AND (session_expires_at IS NULL OR session_expires_at > ?)
            RETURNING device_id
        """

        def confirm():
            connection = TursoConnection(
                database_url=DATABASE_URL,
                auth_token=AUTH_TOKEN,
            )
            return connection.execute(
                confirm_sql,
                [now + 90 * 86400, device_id, replacement_hash, now, now],
            ).fetchone()

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: confirm(), range(2)))
            self.assertEqual(
                sum(row is not None for row in results),
                1,
                "only one confirmation may promote the pending credential",
            )
            current = self.connection.execute(
                """
                SELECT device_id, token_hash, credential_expires_at
                FROM jarvis_ci_rotation_probe WHERE device_id = ?
                """,
                [device_id],
            ).fetchone()
            self.assertEqual(current["token_hash"], replacement_hash)
            self.assertEqual(current["credential_expires_at"], now + 90 * 86400)
            self.assertIsNone(self.connection.execute(
                "SELECT device_id FROM jarvis_ci_rotation_probe WHERE device_id = ? AND token_hash = ?",
                [device_id, old_hash],
            ).fetchone())
            self.assertIsNotNone(self.connection.execute(
                "SELECT device_id FROM jarvis_ci_rotation_probe WHERE device_id = ? AND token_hash = ?",
                [device_id, replacement_hash],
            ).fetchone())
        finally:
            self.connection.execute(
                "DELETE FROM jarvis_ci_rotation_probe WHERE device_id = ?",
                [device_id],
            )


if __name__ == "__main__":
    unittest.main()
