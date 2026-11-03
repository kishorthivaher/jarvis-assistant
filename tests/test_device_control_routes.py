"""Flask route tests for secure device pairing and token lifecycle."""

import os
import unittest
from unittest.mock import MagicMock, patch
from csrf_test_client import csrf_test_client

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-device-route-test-secret-1",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class DevicePairingRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = csrf_test_client(jarvis_app.app)
        self.db = MagicMock()
        self.db.execute.return_value.fetchone.return_value = None
        self.db.execute.return_value.fetchall.return_value = []
        self.db.execute.side_effect = None
        self.db_calls = []

        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        self.patches = [
            patch.object(jarvis_app, "get_db", return_value=self.db),
            patch.object(
                jarvis_app, "shared_conversation_id",
                return_value="test-owner-id",
            ),
            patch.object(
                jarvis_app, "is_server_session_valid",
                return_value=True,
            ),
            patch.object(jarvis_app, "log_audit"),
        ]
        for item in self.patches:
            item.start()

        with self.client.session_transaction() as session:
            session["jarvis_authenticated"] = True
            session["jarvis_server_token"] = "test-session-token"

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()

    def test_pairing_code_is_eight_digits_hashed_and_five_minutes(self):
        response = self.client.post(
            "/api/devices/pairing",
            headers={"Origin": "http://localhost"},
            json={
                "target_platform": "android",
                "session_type": "owner",
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertRegex(body["pairing_code"], r"^[0-9]{8}$")
        self.assertEqual(body["expires_in_seconds"], 300)
        insert = next(
            (call for call in self.db_calls if "INSERT INTO jarvis_device_pairings" in call[0]),
            None,
        )
        self.assertIsNotNone(insert)
        self.assertNotEqual(insert[1][0], body["pairing_code"])
        self.assertEqual(insert[1][1], "test-owner-id")

    def test_owner_mobile_recovery_requires_old_owner_to_be_revoked(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT 1 FROM jarvis_devices WHERE owner_id = ? AND is_owner_device = 1" in sql:
                result.fetchone.return_value = {"occupied": 1}
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/devices/pairing",
            headers={"Origin": "http://localhost"},
            json={"target_platform": "android", "session_type": "owner"},
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(any(
            "INSERT INTO jarvis_device_pairings" in sql
            for sql, _ in self.db_calls
        ))

    def test_owner_mobile_can_be_rebootstrapped_after_revocation(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            # Revoked owner-mobile records are excluded by the active-slot query.
            if "SELECT 1 FROM jarvis_devices WHERE owner_id = ? AND is_owner_device = 1" in sql:
                result.fetchone.return_value = None
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/devices/pairing",
            headers={"Origin": "http://localhost"},
            json={"target_platform": "android", "session_type": "owner"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["pairing_code"])
        self.assertTrue(any(
            "INSERT INTO jarvis_device_pairings" in sql
            for sql, _ in self.db_calls
        ))

    def test_website_cannot_create_additional_device_sessions(self):
        response = self.client.post(
            "/api/devices/pairing",
            headers={"Origin": "http://localhost"},
            json={
                "target_platform": "windows",
                "session_type": "temporary",
                "duration_hours": 2,
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.db_calls, [])

    def test_owner_mobile_session_is_android_only(self):
        response = self.client.post(
            "/api/devices/pairing",
            headers={"Origin": "http://localhost"},
            json={
                "target_platform": "windows",
                "session_type": "owner",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.db_calls, [])

    def test_existing_session_slot_blocks_another_pairing_code(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT device_id, owner_id FROM jarvis_devices" in sql:
                result.fetchone.return_value = {
                    "device_id": "owner-mobile-1",
                    "owner_id": "test-owner-id",
                }
            elif "SELECT 1 FROM jarvis_devices" in sql:
                result.fetchone.return_value = {"occupied": 1}
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/pairing",
            headers={"Authorization": "Bearer owner-mobile-secret"},
            json={
                "target_platform": "windows",
                "session_type": "temporary",
                "duration_hours": 2,
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(any("INSERT INTO jarvis_device_pairings" in sql for sql, _ in self.db_calls))

    def test_owner_mobile_token_can_create_temporary_pairing(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT device_id, owner_id FROM jarvis_devices" in sql:
                result.fetchone.return_value = {
                    "device_id": "owner-mobile-1",
                    "owner_id": "test-owner-id",
                }
            elif "SELECT 1 FROM jarvis_devices" in sql:
                result.fetchone.return_value = None
            else:
                result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/pairing",
            headers={"Authorization": "Bearer owner-mobile-secret"},
            json={
                "target_platform": "windows",
                "session_type": "temporary",
                "duration_hours": 3,
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertRegex(body["pairing_code"], r"^[0-9]{8}$")
        self.assertEqual(body["expires_in_seconds"], 300)
        insert = next(
            call for call in self.db_calls
            if "INSERT INTO jarvis_device_pairings" in call[0]
        )
        self.assertEqual(insert[1][1], "test-owner-id")
        self.assertEqual(insert[1][3], "temporary")
        self.assertEqual(insert[1][5], "windows")
        self.assertNotEqual(insert[1][0], body["pairing_code"])

    def test_non_owner_device_cannot_create_pairing(self):
        response = self.client.post(
            "/api/device-agent/pairing",
            headers={"Authorization": "Bearer regular-device-secret"},
            json={
                "target_platform": "windows",
                "session_type": "permanent",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(any("INSERT INTO jarvis_device_pairings" in sql for sql, _ in self.db_calls))

    def test_revoked_or_expired_owner_mobile_cannot_create_pairing(self):
        for state in ("revoked", "expired"):
            with self.subTest(state=state):
                self.db_calls.clear()

                def execute(sql, params=None):
                    self.db_calls.append((sql, params or []))
                    result = MagicMock()
                    if "SELECT device_id, owner_id FROM jarvis_devices" in sql:
                        # The database lookup excludes revoked and expired owner tokens.
                        result.fetchone.return_value = None
                    else:
                        result.fetchone.return_value = None
                    result.fetchall.return_value = []
                    return result

                self.db.execute.side_effect = execute
                response = self.client.post(
                    "/api/device-agent/pairing",
                    headers={"Authorization": "Bearer stale-owner-mobile-token"},
                    json={
                        "target_platform": "windows",
                        "session_type": "temporary",
                        "duration_hours": 2,
                    },
                )
                self.assertEqual(response.status_code, 403)
                lookup = next(
                    sql for sql, _ in self.db_calls
                    if "SELECT device_id, owner_id FROM jarvis_devices" in sql
                )
                self.assertIn("revoked_at IS NULL", lookup)
                self.assertIn("session_expires_at > ?", lookup)
                self.assertFalse(any(
                    "INSERT INTO jarvis_device_pairings" in sql
                    for sql, _ in self.db_calls
                ))

    def test_owner_mobile_rejects_invalid_temporary_duration(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT device_id, owner_id FROM jarvis_devices" in sql:
                result.fetchone.return_value = {
                    "device_id": "owner-mobile-1",
                    "owner_id": "test-owner-id",
                }
            else:
                result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/pairing",
            headers={"Authorization": "Bearer owner-mobile-secret"},
            json={
                "target_platform": "windows",
                "session_type": "temporary",
                "duration_hours": 721,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(any("INSERT INTO jarvis_device_pairings" in sql for sql, _ in self.db_calls))

    def test_pairing_creation_rejects_missing_origin_header(self):
        response = self.client.post(
            "/api/devices/pairing",
            headers={"Origin": ""},
            json={
                "target_platform": "android",
                "session_type": "owner",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.db_calls, [])

    def test_pairing_creation_rejects_cross_origin_request(self):
        response = self.client.post(
            "/api/devices/pairing",
            headers={
                "Origin": "https://attacker.example",
                "Sec-Fetch-Site": "cross-site",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.db_calls, [])

    def test_claim_returns_token_once_and_stores_only_hash(self):
        calls = {"fetch": 0}

        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "INSERT INTO jarvis_device_pairing_limits" in sql:
                result.fetchone.return_value = {"attempts": 1}
            elif "DELETE FROM jarvis_device_pairings" in sql:
                result.fetchone.return_value = {
                    "owner_id": "test-owner-id",
                    "session_type": "permanent",
                    "session_expires_at": None,
                    "target_platform": "windows",
                }
            elif "INSERT INTO jarvis_devices" in sql:
                result.fetchone.return_value = {"device_id": "device-test"}
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/claim",
            json={
                "pairing_code": "12345678",
                "device_name": "Test Windows PC",
                "platform": "windows",
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["device_token"])
        insert = next(
            call for call in self.db_calls
            if "INSERT INTO jarvis_devices" in call[0]
        )
        self.assertNotEqual(insert[1][4], body["device_token"])
        self.assertEqual(insert[1][3], "windows")

    def test_consumed_pairing_code_cannot_be_replayed(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "INSERT INTO jarvis_device_pairing_limits" in sql:
                result.fetchone.return_value = {"attempts": 2}
            elif "DELETE FROM jarvis_device_pairings" in sql:
                # DELETE ... RETURNING finds no row after the first successful claim.
                result.fetchone.return_value = None
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/claim",
            json={
                "pairing_code": "12345678",
                "device_name": "Replay Attempt",
                "platform": "windows",
            },
        )
        self.assertEqual(response.status_code, 401)
        self.assertIn("already used", response.get_json()["error"])
        self.assertFalse(any(
            "INSERT INTO jarvis_devices" in sql
            for sql, _ in self.db_calls
        ))
        consume = next(
            sql for sql, _ in self.db_calls
            if "DELETE FROM jarvis_device_pairings" in sql
        )
        self.assertIn("RETURNING owner_id", consume)
        self.assertIn("expires_at > ?", consume)

    def test_claim_rejects_race_when_slot_fills_before_atomic_insert(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "INSERT INTO jarvis_device_pairing_limits" in sql:
                result.fetchone.return_value = {"attempts": 1}
            elif "DELETE FROM jarvis_device_pairings" in sql:
                result.fetchone.return_value = {
                    "owner_id": "test-owner-id",
                    "session_type": "permanent",
                    "session_expires_at": None,
                    "target_platform": "windows",
                }
            elif "INSERT INTO jarvis_devices" in sql:
                # Another claim won the slot between the pre-check and insert.
                result.fetchone.return_value = None
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/claim",
            json={
                "pairing_code": "12345678",
                "device_name": "Racing Windows PC",
                "platform": "windows",
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(response.get_json().get("device_token"))
        insert = next(
            sql for sql, _ in self.db_calls if "INSERT INTO jarvis_devices" in sql
        )
        self.assertIn("WHERE NOT EXISTS", insert)
        self.assertIn("RETURNING device_id", insert)

    def test_claim_rejects_invalid_platform_before_database_access(self):
        response = self.client.post(
            "/api/device-agent/claim",
            json={
                "pairing_code": "12345678",
                "device_name": "Linux PC",
                "platform": "linux",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.db_calls, [])

    def test_device_credential_rotation_begin_is_retry_stable_and_atomic(self):
        nonce = "A" * 43
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT device_id FROM jarvis_devices" in sql:
                result.fetchone.return_value = {"device_id": "device-test"}
            elif "UPDATE jarvis_devices" in sql and "pending_rotation_nonce_hash" in sql:
                result.fetchone.return_value = {
                    "device_id": "device-test",
                    "pending_rotation_expires_at": 1900,
                }
            else:
                result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        with patch.object(jarvis_app, "unix_time", return_value=1000):
            first = self.client.post(
                "/api/device-agent/credential/rotation/begin",
                headers={"Authorization": "Bearer " + ("o" * 48)},
                json={"rotation_nonce": nonce},
            )
            second = self.client.post(
                "/api/device-agent/credential/rotation/begin",
                headers={"Authorization": "Bearer " + ("o" * 48)},
                json={"rotation_nonce": nonce},
            )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            first.get_json()["replacement_token"],
            second.get_json()["replacement_token"],
        )
        update = next(
            (sql, params) for sql, params in self.db_calls
            if "UPDATE jarvis_devices" in sql and "pending_rotation_nonce_hash" in sql
        )
        self.assertIn("RETURNING device_id, pending_rotation_expires_at", update[0])
        self.assertIn("token_hash = ?", update[0])
        self.assertNotIn(nonce, str(update[1]))
        self.assertNotIn(first.get_json()["replacement_token"], str(update[1]))

    def test_device_credential_rotation_rejects_different_live_nonce(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT device_id FROM jarvis_devices" in sql:
                result.fetchone.return_value = {"device_id": "device-test"}
            else:
                result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/credential/rotation/begin",
            headers={"Authorization": "Bearer " + ("o" * 48)},
            json={"rotation_nonce": "B" * 43},
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(response.get_json()["success"])

    def test_device_credential_rotation_confirm_promotes_pending_token_atomically(self):
        replacement = "replacement-token-" + ("r" * 40)
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "UPDATE jarvis_devices" in sql and "pending_rotation_token_hash" in sql:
                result.fetchone.return_value = {"device_id": "device-test"}
            else:
                result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        with patch.object(jarvis_app, "unix_time", return_value=2000):
            response = self.client.post(
                "/api/device-agent/credential/rotation/confirm",
                headers={"Authorization": "Bearer " + replacement},
                json={},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["device_id"], "device-test")
        update = next(
            (sql, params) for sql, params in self.db_calls
            if "UPDATE jarvis_devices" in sql and "pending_rotation_token_hash" in sql
        )
        self.assertIn("RETURNING device_id", update[0])
        self.assertIn("pending_rotation_expires_at > ?", update[0])
        self.assertNotIn(replacement, str(update[1]))

    def test_device_credential_rotation_confirm_is_idempotent_after_lost_response(self):
        replacement = "replacement-token-" + ("r" * 40)
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            result.fetchone.return_value = None
            if "SELECT device_id, credential_expires_at FROM jarvis_devices" in sql:
                result.fetchone.return_value = {
                    "device_id": "device-test",
                    "credential_expires_at": 9000,
                }
            return result

        self.db.execute.side_effect = execute
        with patch.object(jarvis_app, "unix_time", return_value=2000):
            response = self.client.post(
                "/api/device-agent/credential/rotation/confirm",
                headers={"Authorization": "Bearer " + replacement},
                json={},
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["already_confirmed"])

    def test_expired_device_credential_is_rejected_by_heartbeat(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/heartbeat",
            headers={"Authorization": "Bearer expired-device-token"},
            json={},
        )
        self.assertEqual(response.status_code, 401)
        lookup = next(sql for sql, _ in self.db_calls if "FROM jarvis_devices" in sql)
        self.assertIn("credential_expires_at IS NULL OR credential_expires_at > ?", lookup)
        self.assertFalse(any("INSERT INTO jarvis_device_heartbeat_limits" in sql for sql, _ in self.db_calls))

    def test_heartbeat_requires_valid_active_device_token(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT device_id, credential_expires_at FROM jarvis_devices" in sql:
                result.fetchone.return_value = {
                    "device_id": "device-test",
                    "credential_expires_at": 9000,
                }
            elif "INSERT INTO jarvis_device_heartbeat_limits" in sql:
                result.fetchone.return_value = {"device_id": "device-test"}
            elif "UPDATE jarvis_devices" in sql:
                result.fetchone.return_value = {"device_id": "device-test"}
            else:
                result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/heartbeat",
            headers={"Authorization": "Bearer test-device-token"},
            json={},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["device_id"], "device-test")
        lookup = next(call for call in self.db_calls if "SELECT device_id, credential_expires_at FROM jarvis_devices" in call[0])
        self.assertNotEqual(lookup[1][0], "test-device-token")
        self.assertTrue(any("INSERT INTO jarvis_device_heartbeat_limits" in call[0] for call in self.db_calls))

    def test_heartbeat_rejects_requests_inside_throttle_window(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT device_id FROM jarvis_devices" in sql:
                result.fetchone.return_value = {"device_id": "device-test"}
            elif "INSERT INTO jarvis_device_heartbeat_limits" in sql:
                result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/heartbeat",
            headers={"Authorization": "Bearer test-device-token"},
            json={},
        )
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.get_json()["retry_after_seconds"], 10)
        self.assertFalse(any("UPDATE jarvis_devices" in call[0] for call in self.db_calls))

    def test_owner_can_list_own_device_command_history(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT device_id FROM jarvis_devices" in sql:
                result.fetchone.return_value = {"device_id": "device-test"}
            elif "FROM jarvis_device_commands" in sql:
                result.fetchall.return_value = [{
                    "command_id": "cmd-1",
                    "action": "apps.launch",
                    "arguments_json": '{"app_id":"notepad"}',
                    "status": "pending_approval",
                    "created_at": 100,
                    "expires_at": 220,
                    "approved_at": None,
                    "claimed_at": None,
                    "completed_at": None,
                    "result_code": None,
                    "result_summary": None,
                }]
            return result

        self.db.execute.side_effect = execute
        response = self.client.get("/api/devices/device-test/commands")
        self.assertEqual(response.status_code, 200)
        command = response.get_json()["commands"][0]
        self.assertEqual(command["arguments"]["app_id"], "notepad")
        self.assertEqual(command["status"], "pending_approval")

    def test_device_command_request_requires_grant_and_enters_approval_state(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT platform FROM jarvis_devices" in sql:
                result.fetchone.return_value = {"platform": "windows"}
            elif "SELECT enabled FROM jarvis_device_permissions" in sql:
                result.fetchone.return_value = {"enabled": 1}
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/devices/device-test/commands",
            headers={"Origin": "http://localhost"},
            json={"action": "apps.launch", "arguments": {"app_id": "notepad"}},
        )
        self.assertEqual(response.status_code, 202)
        payload = response.get_json()
        self.assertEqual(payload["status"], "pending_approval")
        self.assertTrue(payload["confirmation_required"])
        self.assertTrue(any(
            "INSERT INTO jarvis_device_commands" in call[0]
            and "'pending_approval'" in call[0]
            for call in self.db_calls
        ))

    def test_device_command_request_rejects_ungranted_action(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT platform FROM jarvis_devices" in sql:
                result.fetchone.return_value = {"platform": "windows"}
            elif "SELECT enabled FROM jarvis_device_permissions" in sql:
                result.fetchone.return_value = {"enabled": 0}
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/devices/device-test/commands",
            headers={"Origin": "http://localhost"},
            json={"action": "apps.launch", "arguments": {"app_id": "notepad"}},
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(any(
            "INSERT INTO jarvis_device_commands" in call[0]
            for call in self.db_calls
        ))

    def test_device_command_request_rejects_shell_or_extra_arguments(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT platform FROM jarvis_devices" in sql:
                result.fetchone.return_value = {"platform": "windows"}
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/devices/device-test/commands",
            headers={"Origin": "http://localhost"},
            json={
                "action": "apps.launch",
                "arguments": {"app_id": "notepad", "command": "powershell -enc ..."},
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(any(
            "INSERT INTO jarvis_device_commands" in call[0]
            for call in self.db_calls
        ))

    def test_owner_approval_moves_pending_command_to_queue(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT c.action, c.status, c.expires_at, d.platform" in sql:
                result.fetchone.return_value = {
                    "action": "system.shutdown",
                    "status": "pending_approval",
                    "expires_at": int(jarvis_app.unix_time()) + 60,
                    "platform": "windows",
                }
            elif "SELECT enabled FROM jarvis_device_permissions" in sql:
                result.fetchone.return_value = {"enabled": 1}
            elif "UPDATE jarvis_device_commands" in sql and "RETURNING command_id" in sql:
                result.fetchone.return_value = {"command_id": "cmd-test"}
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/devices/device-test/commands/cmd-test/approve",
            headers={"Origin": "http://localhost"},
            json={},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "queued")
        approval_update = next(
            sql for sql, _ in self.db_calls
            if "SET status = 'queued', approved_at" in sql
        )
        self.assertIn("FROM jarvis_device_permissions", approval_update)
        self.assertIn("enabled = 1", approval_update)
        self.assertIn("FROM jarvis_devices", approval_update)
        self.assertIn("revoked_at IS NULL", approval_update)
        self.assertIn("session_expires_at > ?", approval_update)

    def test_agent_command_claim_is_disabled_by_default(self):
        with patch.object(jarvis_app, "env_flag", return_value=False):
            response = self.client.post("/api/device-agent/commands/claim", json={})
        self.assertEqual(response.status_code, 503)
        self.assertIn("disabled", response.get_json()["error"].lower())

    def test_agent_claim_rechecks_device_revocation_atomically(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT command_id, action, arguments_json, expires_at" in sql:
                result.fetchone.return_value = {
                    "command_id": "cmd-atomic",
                    "action": "apps.list",
                    "arguments_json": "{}",
                    "expires_at": 9999999999,
                }
            elif "SELECT enabled FROM jarvis_device_permissions" in sql:
                result.fetchone.return_value = {"enabled": 1}
            elif "SET status = 'claimed'" in sql:
                result.fetchone.return_value = {"command_id": "cmd-atomic"}
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        with (
            patch.object(jarvis_app, "_device_command_relay_enabled", return_value=True),
            patch.object(jarvis_app, "_device_executor_enabled", return_value=True),
            patch.object(jarvis_app, "_device_from_bearer", return_value={
                "device_id": "device-test", "owner_id": "test-owner-id", "platform": "windows"
            }),
        ):
            response = self.client.post(
                "/api/device-agent/commands/claim",
                headers={"Authorization": "Bearer test-device-token"},
            )

        self.assertEqual(response.status_code, 200)
        claim = next(sql for sql, _ in self.db_calls if "SET status = 'claimed'" in sql)
        self.assertIn("EXISTS", claim)
        self.assertIn("revoked_at IS NULL", claim)
        self.assertIn("session_expires_at > ?", claim)
        self.assertIn("FROM jarvis_device_permissions", claim)
        self.assertIn("enabled = 1", claim)

    def test_android_agent_cannot_claim_operations_outside_read_only_allowlist(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT command_id, action, arguments_json, expires_at" in sql:
                result.fetchone.return_value = {
                    "command_id": "cmd-android-launch",
                    "action": "apps.launch",
                    "arguments_json": '{"app_id":"notepad"}',
                    "expires_at": 9999999999,
                }
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        with (
            patch.object(jarvis_app, "_device_command_relay_enabled", return_value=True),
            patch.object(jarvis_app, "_device_executor_enabled", return_value=True),
            patch.object(jarvis_app, "_device_from_bearer", return_value={
                "device_id": "android-test", "owner_id": "test-owner-id", "platform": "android"
            }),
        ):
            response = self.client.post(
                "/api/device-agent/commands/claim",
                headers={"Authorization": "Bearer android-device-token"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()["command"])
        self.assertTrue(any(
            "unsupported_android_operation" in sql
            for sql, _ in self.db_calls
        ))
        self.assertFalse(any(
            "SET status = 'claimed'" in sql
            for sql, _ in self.db_calls
        ))

    def test_agent_ack_rechecks_device_revocation_atomically(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "UPDATE jarvis_device_commands" in sql and "RETURNING command_id, action" in sql:
                result.fetchone.return_value = {"command_id": "cmd-atomic", "action": "apps.list"}
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        with (
            patch.object(jarvis_app, "_device_command_relay_enabled", return_value=True),
            patch.object(jarvis_app, "_device_from_bearer", return_value={
                "device_id": "device-test", "owner_id": "test-owner-id", "platform": "windows"
            }),
        ):
            response = self.client.post(
                "/api/device-agent/commands/cmd-atomic/ack",
                headers={"Authorization": "Bearer test-device-token"},
                json={"status": "completed", "result_code": "ok", "result_summary": "Done"},
            )

        self.assertEqual(response.status_code, 200)
        update = next(sql for sql, _ in self.db_calls if "RETURNING command_id, action" in sql)
        self.assertIn("EXISTS", update)
        self.assertIn("revoked_at IS NULL", update)
        self.assertIn("session_expires_at > ?", update)
        self.assertIn("expires_at > ?", update)
        self.assertIn("claim_lease_expires_at > ?", update)

    def test_agent_claim_returns_no_command_if_device_is_revoked_during_claim(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT command_id, action, arguments_json, expires_at" in sql:
                result.fetchone.return_value = {
                    "command_id": "cmd-revoked",
                    "action": "apps.list",
                    "arguments_json": "{}",
                    "expires_at": 9999999999,
                }
            elif "SELECT enabled FROM jarvis_device_permissions" in sql:
                result.fetchone.return_value = {"enabled": 1}
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        with (
            patch.object(jarvis_app, "_device_command_relay_enabled", return_value=True),
            patch.object(jarvis_app, "_device_executor_enabled", return_value=True),
            patch.object(jarvis_app, "_device_from_bearer", return_value={
                "device_id": "device-test", "owner_id": "test-owner-id", "platform": "windows"
            }),
        ):
            response = self.client.post(
                "/api/device-agent/commands/claim",
                headers={"Authorization": "Bearer test-device-token"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()["command"])
        self.assertTrue(any("SET status = 'claimed'" in sql for sql, _ in self.db_calls))

    def test_agent_ack_rejects_if_device_is_revoked_during_ack(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        with (
            patch.object(jarvis_app, "_device_command_relay_enabled", return_value=True),
            patch.object(jarvis_app, "_device_from_bearer", return_value={
                "device_id": "device-test", "owner_id": "test-owner-id", "platform": "windows"
            }),
        ):
            response = self.client.post(
                "/api/device-agent/commands/cmd-revoked/ack",
                headers={"Authorization": "Bearer test-device-token"},
                json={"status": "completed", "result_code": "ok", "result_summary": "Done"},
            )

        self.assertEqual(response.status_code, 409)
        self.assertIn("not claimable", response.get_json()["error"].lower())
        update = next(sql for sql, _ in self.db_calls if "RETURNING command_id, action" in sql)
        self.assertIn("EXISTS", update)
        self.assertIn("revoked_at IS NULL", update)

    def test_owner_can_cancel_pending_command(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "UPDATE jarvis_device_commands" in sql and "owner_cancelled" in sql:
                result.fetchone.return_value = {"action": "apps.launch"}
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/devices/device-test/commands/cmd-cancel/cancel",
            headers={"Origin": "http://localhost"},
            json={},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "cancelled")
        self.assertTrue(any(
            "status IN ('pending_approval', 'queued')" in sql
            for sql, _ in self.db_calls
        ))

    def test_owner_cannot_cancel_already_claimed_command(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "UPDATE jarvis_device_commands" in sql and "owner_cancelled" in sql:
                result.fetchone.return_value = None
            elif "SELECT c.status FROM jarvis_device_commands" in sql:
                result.fetchone.return_value = {"status": "claimed"}
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/devices/device-test/commands/cmd-claimed/cancel",
            headers={"Origin": "http://localhost"},
            json={},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["status"], "claimed")

    def test_claim_endpoint_marks_expired_lease_failed_without_replay(self):
        with patch.object(jarvis_app, "env_flag", return_value=True), \
             patch.object(
                 jarvis_app, "_device_from_bearer",
                 return_value={"device_id": "device-test"},
             ):
            response = self.client.post(
                "/api/device-agent/commands/claim",
                headers={"Authorization": "Bearer test-device-token"},
                json={},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()["command"])
        recovery = next(
            (sql, params) for sql, params in self.db_calls
            if "claim_lease_expires_at <= ?" in sql and "claim_lease_expired" in sql
        )
        self.assertIn("SET status = 'failed'", recovery[0])
        self.assertEqual(recovery[1][1], "device-test")

    def test_agent_rejects_duplicate_acknowledgement_replay(self):
        command_state = {"status": "claimed"}

        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if (
                "UPDATE jarvis_device_commands" in sql
                and "RETURNING command_id, action" in sql
            ):
                # Model the database's conditional UPDATE: only the first
                # acknowledgement can transition a claimed command.
                if command_state["status"] == "claimed":
                    command_state["status"] = params[0]
                    result.fetchone.return_value = {
                        "command_id": "cmd-replay",
                        "action": "apps.list",
                    }
                else:
                    result.fetchone.return_value = None
            else:
                result.fetchone.return_value = None
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        with (
            patch.object(jarvis_app, "_device_command_relay_enabled", return_value=True),
            patch.object(jarvis_app, "_device_from_bearer", return_value={
                "device_id": "device-test",
                "owner_id": "test-owner-id",
                "platform": "windows",
            }),
        ):
            headers = {"Authorization": "Bearer test-device-token"}
            payload = {
                "status": "completed",
                "result_code": "ok",
                "result_summary": "Completed once",
            }
            first = self.client.post(
                "/api/device-agent/commands/cmd-replay/ack",
                headers=headers,
                json=payload,
            )
            second = self.client.post(
                "/api/device-agent/commands/cmd-replay/ack",
                headers=headers,
                json=payload,
            )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(command_state["status"], "completed")
        acknowledgement_updates = [
            sql for sql, _ in self.db_calls
            if "RETURNING command_id, action" in sql
        ]
        self.assertEqual(len(acknowledgement_updates), 2)
        self.assertTrue(all("status = 'claimed'" in sql for sql in acknowledgement_updates))

    def test_device_agent_can_sync_its_own_permission_snapshot(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT device_id, platform, session_type, is_owner_device," in sql:
                result.fetchone.return_value = {
                    "device_id": "device-test",
                    "platform": "windows",
                    "session_type": "permanent",
                    "is_owner_device": 0,
                    "credential_expires_at": 9000,
                }
            elif "SELECT action, enabled FROM jarvis_device_permissions" in sql:
                result.fetchall.return_value = [
                    {"action": "apps.launch", "enabled": 1}
                ]
            return result

        self.db.execute.side_effect = execute
        response = self.client.get(
            "/api/device-agent/permissions",
            headers={"Authorization": "Bearer test-device-token"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["permissions"]["apps.launch"])
        self.assertFalse(body["permissions"]["system.shutdown"])
        self.assertTrue(body["remote_execution_enabled"] is False)

    def test_device_agent_permission_sync_rejects_missing_token(self):
        response = self.client.get("/api/device-agent/permissions")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.db_calls, [])

    def test_heartbeat_rejects_missing_bearer_token(self):
        response = self.client.post("/api/device-agent/heartbeat", json={})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.db_calls, [])


    def test_get_device_permissions_defaults_everything_to_disabled(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            if "SELECT platform FROM jarvis_devices" in sql:
                result.fetchone.return_value = {"platform": "windows"}
            elif "SELECT action, enabled FROM jarvis_device_permissions" in sql:
                result.fetchall.return_value = [
                    {"action": "apps.launch", "enabled": 1}
                ]
            else:
                result.fetchone.return_value = None
                result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        response = self.client.get("/api/devices/device-test/permissions")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["permissions"]["apps.launch"])
        self.assertFalse(body["permissions"]["system.shutdown"])
        self.assertIn("system.shutdown", body["confirmation_required"])

    def test_update_device_permissions_accepts_only_platform_allowlist(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            result.fetchone.return_value = {"platform": "windows"}
            result.fetchall.return_value = []
            return result

        self.db.execute.side_effect = execute
        response = self.client.put(
            "/api/devices/device-test/permissions",
            headers={"Origin": "http://localhost"},
            json={"permissions": {"apps.launch": True, "system.shutdown": False}},
        )
        self.assertEqual(response.status_code, 200)
        writes = [
            call for call in self.db_calls
            if "INSERT INTO jarvis_device_permissions" in call[0]
        ]
        self.assertEqual(len(writes), 2)
        self.assertEqual(writes[0][1][1:3], ["apps.launch", 1])
        self.assertEqual(writes[1][1][1:3], ["system.shutdown", 0])

    def test_update_device_permissions_rejects_unknown_actions(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            result.fetchone.return_value = {"platform": "android"}
            return result

        self.db.execute.side_effect = execute
        response = self.client.put(
            "/api/devices/device-test/permissions",
            headers={"Origin": "http://localhost"},
            json={"permissions": {"system.shutdown": True}},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(any(
            "INSERT INTO jarvis_device_permissions" in call[0]
            for call in self.db_calls
        ))

    def test_all_browser_device_mutations_reject_cross_origin_requests(self):
        attacker_origin = {"Origin": "https://attacker.example"}
        responses = [
            self.client.post(
                "/api/devices/device-test/commands",
                headers=attacker_origin,
                json={"action": "apps.launch", "arguments": {"app_id": "notepad"}},
            ),
            self.client.post(
                "/api/devices/device-test/commands/cmd-test/approve",
                headers=attacker_origin,
                json={},
            ),
            self.client.post(
                "/api/devices/device-test/commands/cmd-test/cancel",
                headers=attacker_origin,
                json={},
            ),
            self.client.delete(
                "/api/devices/device-test",
                headers=attacker_origin,
            ),
        ]

        self.assertEqual([response.status_code for response in responses], [403] * 4)
        self.assertEqual(self.db_calls, [])

    def test_update_device_permissions_rejects_cross_origin(self):
        response = self.client.put(
            "/api/devices/device-test/permissions",
            headers={"Origin": "https://attacker.example"},
            json={"permissions": {"apps.launch": True}},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.db_calls, [])


    def test_rotation_begin_rejects_malformed_nonce_before_database_access(self):
        response = self.client.post(
            "/api/device-agent/credential/rotation/begin",
            headers={"Authorization": "Bearer " + ("o" * 48)},
            json={"rotation_nonce": "weak"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.db_calls, [])

    def test_old_token_cannot_replay_rotation_after_promotion(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/credential/rotation/begin",
            headers={"Authorization": "Bearer " + ("o" * 48)},
            json={"rotation_nonce": "A" * 43},
        )
        self.assertEqual(response.status_code, 401)
        candidate_query = next(
            sql for sql, _ in self.db_calls
            if "SELECT device_id FROM jarvis_devices" in sql
        )
        self.assertIn("token_hash = ?", candidate_query)
        self.assertIn("revoked_at IS NULL", candidate_query)
        self.assertIn("credential_expires_at > ?", candidate_query)

    def test_rotation_confirm_rejects_unknown_replacement_token(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            result.fetchone.return_value = None
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/credential/rotation/confirm",
            headers={"Authorization": "Bearer " + ("x" * 48)},
            json={},
        )
        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.get_json()["success"])
        self.assertTrue(any(
            "pending_rotation_token_hash" in sql for sql, _ in self.db_calls
        ))
        self.assertTrue(any(
            "SELECT device_id, credential_expires_at FROM jarvis_devices" in sql
            for sql, _ in self.db_calls
        ))

if __name__ == "__main__":
    unittest.main()
