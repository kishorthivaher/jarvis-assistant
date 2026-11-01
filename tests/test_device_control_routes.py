"""Flask route tests for secure device pairing and token lifecycle."""

import os
import unittest
from unittest.mock import MagicMock, patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-device-route-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class DevicePairingRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = jarvis_app.app.test_client()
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
                result.fetchone.return_value = {"owner_id": "test-owner-id"}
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

    def test_heartbeat_requires_valid_active_device_token(self):
        def execute(sql, params=None):
            self.db_calls.append((sql, params or []))
            result = MagicMock()
            result.fetchone.return_value = (
                {"device_id": "device-test"}
                if "UPDATE jarvis_devices" in sql else None
            )
            return result

        self.db.execute.side_effect = execute
        response = self.client.post(
            "/api/device-agent/heartbeat",
            headers={"Authorization": "Bearer test-device-token"},
            json={},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["device_id"], "device-test")
        update = next(call for call in self.db_calls if "UPDATE jarvis_devices" in call[0])
        self.assertNotEqual(update[1][1], "test-device-token")

    def test_heartbeat_rejects_missing_bearer_token(self):
        response = self.client.post("/api/device-agent/heartbeat", json={})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.db_calls, [])


if __name__ == "__main__":
    unittest.main()
