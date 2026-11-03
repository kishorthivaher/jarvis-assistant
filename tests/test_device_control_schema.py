"""Isolated SQLite tests for the universal device-control pairing schema."""

import pathlib
import sqlite3
import time
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


class DeviceControlSchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        schema = (ROOT / "device_control" / "schema.sql").read_text(
            encoding="utf-8"
        )
        self.db.executescript(schema)

    def tearDown(self):
        self.db.close()

    def test_supported_platforms_and_owner_index(self):
        now = int(time.time())
        self.db.execute(
            """INSERT INTO jarvis_devices
               (device_id, owner_id, device_name, platform, token_hash,
                created_at, last_seen_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("d1", "owner", "Windows PC", "windows", "hash-1", now, now),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                """INSERT INTO jarvis_devices
                   (device_id, owner_id, device_name, platform, token_hash,
                    created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                ("d2", "owner", "Unsupported", "linux", "hash-2", now),
            )

    def test_owner_and_temporary_session_metadata_exists(self):
        pairing_columns = {
            row["name"]
            for row in self.db.execute(
                "PRAGMA table_info(jarvis_device_pairings)"
            ).fetchall()
        }
        device_columns = {
            row["name"]
            for row in self.db.execute(
                "PRAGMA table_info(jarvis_devices)"
            ).fetchall()
        }
        self.assertTrue({
            "session_type", "session_expires_at", "target_platform"
        }.issubset(pairing_columns))
        self.assertTrue({
            "session_type", "session_expires_at", "is_owner_device"
        }.issubset(device_columns))

    def test_pairing_challenge_is_single_use(self):
        now = int(time.time())
        self.db.execute(
            """INSERT INTO jarvis_device_pairings
               (code_hash, owner_id, expires_at, attempts)
               VALUES (?, ?, ?, 0)""",
            ("code-hash", "owner", now + 300),
        )
        statement = """
            DELETE FROM jarvis_device_pairings
            WHERE code_hash = ? AND expires_at > ?
            RETURNING owner_id
        """
        claimed = self.db.execute(
            statement, ("code-hash", now)
        ).fetchone()
        replay = self.db.execute(
            statement, ("code-hash", now)
        ).fetchone()
        self.assertEqual(claimed["owner_id"], "owner")
        self.assertIsNone(replay)

    def test_pairing_attempt_limit_resets_after_window(self):
        now = int(time.time())
        statement = """
            INSERT INTO jarvis_device_pairing_limits
                (ip_hash, window_started_at, attempts)
            VALUES (?, ?, 1)
            ON CONFLICT(ip_hash) DO UPDATE SET
                attempts = CASE
                    WHEN jarvis_device_pairing_limits.window_started_at <= ?
                    THEN 1
                    ELSE jarvis_device_pairing_limits.attempts + 1
                END,
                window_started_at = CASE
                    WHEN jarvis_device_pairing_limits.window_started_at <= ?
                    THEN ?
                    ELSE jarvis_device_pairing_limits.window_started_at
                END
            RETURNING attempts
        """
        values = ("global", now, now - 600, now - 600, now)
        self.assertEqual(self.db.execute(statement, values).fetchone()["attempts"], 1)
        self.assertEqual(self.db.execute(statement, values).fetchone()["attempts"], 2)
        reset_values = ("global", now + 601, now + 1, now + 1, now + 601)
        self.assertEqual(
            self.db.execute(statement, reset_values).fetchone()["attempts"], 1
        )


    def test_device_token_rotation_columns_exist_in_fresh_schema(self):
        columns = {
            row["name"]
            for row in self.db.execute(
                "PRAGMA table_info(jarvis_devices)"
            ).fetchall()
        }
        self.assertTrue({
            "credential_expires_at",
            "pending_rotation_nonce_hash",
            "pending_rotation_token_hash",
            "pending_rotation_expires_at",
        }.issubset(columns))

    def test_device_command_schema_requires_valid_state_and_device(self):
        now = int(time.time())
        self.db.execute(
            """INSERT INTO jarvis_devices
               (device_id, owner_id, device_name, platform, token_hash, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("d-command", "owner", "Windows PC", "windows", "hash-c", now),
        )
        self.db.execute(
            """INSERT INTO jarvis_device_commands
               (command_id, device_id, action, arguments_json, status, created_at, expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("cmd-1", "d-command", "device.status", "{}", "pending_approval", now, now + 120),
        )
        row = self.db.execute(
            "SELECT status, expires_at FROM jarvis_device_commands WHERE command_id = ?",
            ("cmd-1",),
        ).fetchone()
        self.assertEqual(row["status"], "pending_approval")
        self.assertEqual(row["expires_at"], now + 120)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                """INSERT INTO jarvis_device_commands
                   (command_id, device_id, action, arguments_json, status, created_at, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                ("cmd-2", "d-command", "device.status", "{}", "running", now, now + 120),
            )

    def test_command_claim_lease_is_persisted(self):
        columns = {
            row["name"]
            for row in self.db.execute("PRAGMA table_info(jarvis_device_commands)").fetchall()
        }
        self.assertIn("claim_lease_expires_at", columns)

        now = int(time.time())
        self.db.execute(
            """INSERT INTO jarvis_devices
               (device_id, owner_id, device_name, platform, token_hash, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("d-lease", "owner", "Windows PC", "windows", "hash-lease", now),
        )
        self.db.execute(
            """INSERT INTO jarvis_device_commands
               (command_id, device_id, action, arguments_json, status,
                created_at, expires_at, claimed_at, claim_lease_expires_at)
               VALUES (?, ?, ?, ?, 'claimed', ?, ?, ?, ?)""",
            ("cmd-lease", "d-lease", "device.status", "{}", now, now + 120, now, now + 90),
        )
        row = self.db.execute(
            "SELECT status, claim_lease_expires_at FROM jarvis_device_commands WHERE command_id = ?",
            ("cmd-lease",),
        ).fetchone()
        self.assertEqual(row["status"], "claimed")
        self.assertEqual(row["claim_lease_expires_at"], now + 90)

    def test_heartbeat_throttle_schema_is_per_device(self):
        now = int(time.time())
        self.db.execute(
            """INSERT INTO jarvis_devices
               (device_id, owner_id, device_name, platform, token_hash, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("d-heartbeat", "owner", "Windows PC", "windows", "hash-h", now),
        )
        statement = """
            INSERT INTO jarvis_device_heartbeat_limits (device_id, last_request_at)
            VALUES (?, ?)
            ON CONFLICT(device_id) DO UPDATE SET
                last_request_at = excluded.last_request_at
            WHERE jarvis_device_heartbeat_limits.last_request_at <= excluded.last_request_at - 10
            RETURNING device_id
        """
        self.assertEqual(
            self.db.execute(statement, ("d-heartbeat", now)).fetchone()["device_id"],
            "d-heartbeat",
        )
        self.assertIsNone(
            self.db.execute(statement, ("d-heartbeat", now + 5)).fetchone()
        )
        self.assertEqual(
            self.db.execute(statement, ("d-heartbeat", now + 10)).fetchone()["device_id"],
            "d-heartbeat",
        )

    def test_device_permissions_schema_defaults_to_disabled(self):
        now = int(time.time())
        self.db.execute(
            """INSERT INTO jarvis_devices
               (device_id, owner_id, device_name, platform, token_hash, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("d-permissions", "owner", "Windows PC", "windows", "hash-p", now),
        )
        self.db.execute(
            """INSERT INTO jarvis_device_permissions
               (device_id, action, updated_at)
               VALUES (?, ?, ?)""",
            ("d-permissions", "apps.launch", now),
        )
        row = self.db.execute(
            """SELECT enabled FROM jarvis_device_permissions
               WHERE device_id = ? AND action = ?""",
            ("d-permissions", "apps.launch"),
        ).fetchone()
        self.assertEqual(row["enabled"], 0)


if __name__ == "__main__":
    unittest.main()
