"""Endpoint-level security tests for Admin Device session management.

These tests use an isolated in-memory SQLite database and never contact the
configured JARVIS/Turso database. Email delivery is mocked.
"""
import os
import re
import sqlite3
import unittest
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "jarvis-isolated-endpoint-tests-only")

import app as jarvis_app


class AdminDeviceEndpointTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.executescript("""
            CREATE TABLE jarvis_sessions (
                token_hash TEXT PRIMARY KEY,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                revoked_at INTEGER,
                auth_epoch INTEGER NOT NULL
            );
            CREATE TABLE jarvis_security (
                id INTEGER PRIMARY KEY,
                auth_epoch INTEGER NOT NULL
            );
            CREATE TABLE jarvis_session_metadata (
                token_hash TEXT PRIMARY KEY,
                device_name TEXT,
                platform TEXT,
                user_agent TEXT,
                last_active_at INTEGER,
                FOREIGN KEY (token_hash) REFERENCES jarvis_sessions(token_hash)
            );
            CREATE TABLE jarvis_session_admin (
                id INTEGER PRIMARY KEY,
                token_hash TEXT NOT NULL,
                assigned_at INTEGER NOT NULL
            );
            CREATE TABLE jarvis_admin_transfer_otp (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                code_hash TEXT NOT NULL,
                target_token_hash TEXT NOT NULL,
                requester_token_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_sent_at INTEGER NOT NULL
            );
            CREATE TABLE jarvis_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                target TEXT,
                status TEXT NOT NULL,
                details TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
        """)
        self.connection.execute(
            "INSERT INTO jarvis_security (id, auth_epoch) VALUES (1, 1)"
        )
        self.db_patch = patch.object(jarvis_app, "get_db", return_value=self.connection)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.addCleanup(self.connection.close)
        self.client = jarvis_app.app.test_client()
        self.admin_token = "admin-session-token"
        self.normal_token = "normal-session-token"
        self.admin_hash = jarvis_app._session_token_hash(self.admin_token)
        self.normal_hash = jarvis_app._session_token_hash(self.normal_token)
        self._add_session(self.admin_hash, "Admin device")
        self._add_session(self.normal_hash, "Normal device")
        self.connection.execute(
            "INSERT INTO jarvis_session_admin (id, token_hash, assigned_at) VALUES (1, ?, ?)",
            [self.admin_hash, jarvis_app.unix_time()],
        )

    def _add_session(self, token_hash, name):
        now = jarvis_app.unix_time()
        self.connection.execute(
            """INSERT INTO jarvis_sessions
               (token_hash, created_at, expires_at, revoked_at, auth_epoch)
               VALUES (?, ?, ?, NULL, 1)""",
            [token_hash, now, now + 3600],
        )
        self.connection.execute(
            """INSERT INTO jarvis_session_metadata
               (token_hash, device_name, platform, user_agent, last_active_at)
               VALUES (?, ?, 'test', 'endpoint-test', ?)""",
            [token_hash, name, now],
        )

    def _authenticate(self, token):
        with self.client.session_transaction() as browser_session:
            browser_session["jarvis_authenticated"] = True
            browser_session["jarvis_server_token"] = token

    def _same_origin(self):
        return {"Origin": "http://localhost"}

    def test_normal_session_cannot_list_authenticated_sessions(self):
        self._authenticate(self.normal_token)
        response = self.client.get("/api/device-management/sessions")
        self.assertEqual(response.status_code, 403)

    def test_normal_session_cannot_revoke_another_session(self):
        self._authenticate(self.normal_token)
        response = self.client.delete(
            f"/api/device-management/sessions/{self.admin_hash}",
            headers=self._same_origin(),
        )
        self.assertEqual(response.status_code, 403)
        row = self.connection.execute(
            "SELECT revoked_at FROM jarvis_sessions WHERE token_hash = ?",
            [self.admin_hash],
        ).fetchone()
        self.assertIsNone(row["revoked_at"])

    def test_admin_can_revoke_a_normal_session(self):
        self._authenticate(self.admin_token)
        response = self.client.delete(
            f"/api/device-management/sessions/{self.normal_hash}",
            headers=self._same_origin(),
        )
        self.assertEqual(response.status_code, 200)
        row = self.connection.execute(
            "SELECT revoked_at FROM jarvis_sessions WHERE token_hash = ?",
            [self.normal_hash],
        ).fetchone()
        self.assertIsNotNone(row["revoked_at"])

    def test_admin_cannot_logout_and_orphan_admin_ownership(self):
        self._authenticate(self.admin_token)
        response = self.client.post(
            "/auth/logout",
            headers=self._same_origin(),
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Transfer Admin access", response.get_json()["message"])
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id = 1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.admin_hash)
        session_row = self.connection.execute(
            "SELECT revoked_at FROM jarvis_sessions WHERE token_hash = ?",
            [self.admin_hash],
        ).fetchone()
        self.assertIsNone(session_row["revoked_at"])

    def test_admin_logout_rejects_cross_origin_request(self):
        self._authenticate(self.admin_token)
        response = self.client.post(
            "/auth/logout",
            headers={"Origin": "https://attacker.example"},
        )
        self.assertEqual(response.status_code, 403)
        session_row = self.connection.execute(
            "SELECT revoked_at FROM jarvis_sessions WHERE token_hash = ?",
            [self.admin_hash],
        ).fetchone()
        self.assertIsNone(session_row["revoked_at"])

    def test_auth_logout_fails_closed_when_origin_metadata_is_missing(self):
        self._authenticate(self.admin_token)
        response = self.client.post("/auth/logout")
        self.assertEqual(response.status_code, 403)
        self.assertIn("origin could not be verified", response.get_json()["message"])
        session_row = self.connection.execute(
            "SELECT revoked_at FROM jarvis_sessions WHERE token_hash = ?",
            [self.admin_hash],
        ).fetchone()
        self.assertIsNone(session_row["revoked_at"])

    def test_admin_session_revocation_rejects_cross_origin_request(self):
        self._authenticate(self.admin_token)
        response = self.client.delete(
            f"/api/device-management/sessions/{self.normal_hash}",
            headers={"Origin": "https://attacker.example"},
        )
        self.assertEqual(response.status_code, 403)
        session_row = self.connection.execute(
            "SELECT revoked_at FROM jarvis_sessions WHERE token_hash = ?",
            [self.normal_hash],
        ).fetchone()
        self.assertIsNone(session_row["revoked_at"])

    def test_admin_transfer_request_and_verify_reject_cross_origin(self):
        self._authenticate(self.admin_token)
        headers = {"Origin": "https://attacker.example"}
        request_response = self.client.post(
            "/api/device-management/admin-transfer/request",
            json={"target_session_ref": self.normal_hash},
            headers=headers,
        )
        verify_response = self.client.post(
            "/api/device-management/admin-transfer/verify",
            json={"otp": "123456"},
            headers=headers,
        )
        self.assertEqual(request_response.status_code, 403)
        self.assertEqual(verify_response.status_code, 403)
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone())
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id=1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.admin_hash)

    def test_global_session_revocation_clears_stale_admin_and_transfer_otp(self):
        now = jarvis_app.unix_time()
        self.connection.execute(
            """INSERT INTO jarvis_admin_transfer_otp
               (id, code_hash, target_token_hash, requester_token_hash,
                expires_at, attempts, last_sent_at)
               VALUES (1, 'otp-hash', ?, ?, ?, 0, ?)""",
            [self.normal_hash, self.admin_hash, now + 300, now],
        )
        self.assertTrue(jarvis_app.revoke_all_server_sessions())
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_session_admin WHERE id = 1"
        ).fetchone())
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id = 1"
        ).fetchone())
        revoked = self.connection.execute(
            "SELECT COUNT(*) AS count FROM jarvis_sessions WHERE revoked_at IS NOT NULL"
        ).fetchone()
        self.assertEqual(revoked["count"], 2)

    def test_session_cleanup_deletes_metadata_before_foreign_key_parent_rows(self):
        self.connection.execute(
            "UPDATE jarvis_sessions SET revoked_at=? WHERE token_hash=?",
            [jarvis_app.unix_time(), self.normal_hash],
        )
        self.assertTrue(jarvis_app.cleanup_server_sessions())
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_sessions WHERE token_hash=?",
            [self.normal_hash],
        ).fetchone())
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_session_metadata WHERE token_hash=?",
            [self.normal_hash],
        ).fetchone())
        self.assertIsNotNone(self.connection.execute(
            "SELECT 1 FROM jarvis_sessions WHERE token_hash=?",
            [self.admin_hash],
        ).fetchone())

    def test_stale_otp_cannot_transfer_after_concurrent_replacement(self):
        self._authenticate(self.admin_token)
        now = jarvis_app.unix_time()
        old_code = "123456"
        old_hash = jarvis_app._device_secret_hash("admin-transfer-otp", old_code)
        replacement_hash = jarvis_app._device_secret_hash("admin-transfer-otp", "654321")
        self.connection.execute(
            """INSERT INTO jarvis_admin_transfer_otp
               (id, code_hash, target_token_hash, requester_token_hash,
                expires_at, attempts, last_sent_at)
               VALUES (1, ?, ?, ?, ?, 0, ?)""",
            [old_hash, self.normal_hash, self.admin_hash, now + 300, now],
        )

        original_hash_function = jarvis_app._device_secret_hash

        def replace_otp_after_initial_read(purpose, value):
            digest = original_hash_function(purpose, value)
            self.connection.execute(
                "UPDATE jarvis_admin_transfer_otp SET code_hash = ? WHERE id = 1",
                [replacement_hash],
            )
            return digest

        with patch.object(
            jarvis_app, "_device_secret_hash",
            side_effect=replace_otp_after_initial_read,
        ):
            response = self.client.post(
                "/api/device-management/admin-transfer/verify",
                json={"otp": old_code},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 409)
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id = 1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.admin_hash)

    def test_initial_admin_claim_requires_recovery_email_otp(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        status = self.client.get("/api/device-management/admin-status")
        self.assertEqual(status.status_code, 200)
        self.assertFalse(status.get_json()["admin_configured"])

        class MailResponse:
            def raise_for_status(self):
                return None

        with patch.multiple(
            jarvis_app,
            BREVO_API_KEY="test-key",
            BREVO_SENDER_EMAIL="sender@example.invalid",
            BREVO_SENDER_NAME="JARVIS Test",
            JARVIS_RECOVERY_EMAIL="recovery@example.invalid",
        ), patch.object(jarvis_app.requests, "post", return_value=MailResponse()) as send:
            requested = self.client.post(
                "/api/device-management/admin-bootstrap/request",
                json={},
                headers=self._same_origin(),
            )
            self.assertEqual(requested.status_code, 200)
            code_match = re.search(
                r"Code: ([0-9]{6})",
                send.call_args.kwargs["json"]["textContent"],
            )
            self.assertIsNotNone(code_match)

        verified = self.client.post(
            "/api/device-management/admin-bootstrap/verify",
            json={"otp": code_match.group(1)},
            headers=self._same_origin(),
        )
        self.assertEqual(verified.status_code, 200)
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id = 1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.normal_hash)
        remaining_otp = self.connection.execute(
            "SELECT id FROM jarvis_admin_transfer_otp WHERE id = 1"
        ).fetchone()
        self.assertIsNone(remaining_otp)

        replay = self.client.post(
            "/api/device-management/admin-bootstrap/verify",
            json={"otp": code_match.group(1)},
            headers=self._same_origin(),
        )
        self.assertEqual(replay.status_code, 409)

    def test_revoked_session_cannot_request_initial_admin_otp(self):
        self.connection.execute(
            "UPDATE jarvis_sessions SET revoked_at=? WHERE token_hash=?",
            [jarvis_app.unix_time(), self.normal_hash],
        )
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        with patch.multiple(
            jarvis_app,
            BREVO_API_KEY="test-key",
            BREVO_SENDER_EMAIL="sender@example.invalid",
            BREVO_SENDER_NAME="JARVIS Test",
            JARVIS_RECOVERY_EMAIL="recovery@example.invalid",
        ), patch.object(jarvis_app.requests, "post") as send:
            response = self.client.post(
                "/api/device-management/admin-bootstrap/request",
                json={},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 401)
        send.assert_not_called()
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone())

    def test_initial_admin_request_rechecks_session_at_atomic_otp_reservation(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        original_hash_function = jarvis_app._device_secret_hash

        def revoke_session_after_precheck(purpose, value):
            digest = original_hash_function(purpose, value)
            self.connection.execute(
                "UPDATE jarvis_sessions SET revoked_at=? WHERE token_hash=?",
                [jarvis_app.unix_time(), self.normal_hash],
            )
            return digest

        with patch.multiple(
            jarvis_app,
            BREVO_API_KEY="test-key",
            BREVO_SENDER_EMAIL="sender@example.invalid",
            BREVO_SENDER_NAME="JARVIS Test",
            JARVIS_RECOVERY_EMAIL="recovery@example.invalid",
        ), patch.object(
            jarvis_app, "_device_secret_hash",
            side_effect=revoke_session_after_precheck,
        ), patch.object(jarvis_app.requests, "post") as send:
            response = self.client.post(
                "/api/device-management/admin-bootstrap/request",
                json={},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 409)
        send.assert_not_called()
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone())

    def test_initial_admin_request_rechecks_auth_epoch_at_atomic_otp_reservation(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        original_hash_function = jarvis_app._device_secret_hash

        def invalidate_auth_epoch_after_precheck(purpose, value):
            digest = original_hash_function(purpose, value)
            self.connection.execute(
                "UPDATE jarvis_security SET auth_epoch = auth_epoch + 1 WHERE id = 1"
            )
            return digest

        with patch.multiple(
            jarvis_app,
            BREVO_API_KEY="test-key",
            BREVO_SENDER_EMAIL="sender@example.invalid",
            BREVO_SENDER_NAME="JARVIS Test",
            JARVIS_RECOVERY_EMAIL="recovery@example.invalid",
        ), patch.object(
            jarvis_app, "_device_secret_hash",
            side_effect=invalidate_auth_epoch_after_precheck,
        ), patch.object(jarvis_app.requests, "post") as send:
            response = self.client.post(
                "/api/device-management/admin-bootstrap/request",
                json={},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 409)
        send.assert_not_called()
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone())

    def test_initial_admin_email_delivery_failure_clears_pending_otp(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        with patch.multiple(
            jarvis_app,
            BREVO_API_KEY="test-key",
            BREVO_SENDER_EMAIL="sender@example.invalid",
            BREVO_SENDER_NAME="JARVIS Test",
            JARVIS_RECOVERY_EMAIL="recovery@example.invalid",
        ), patch.object(
            jarvis_app.requests,
            "post",
            side_effect=jarvis_app.requests.RequestException("simulated mail failure"),
        ):
            response = self.client.post(
                "/api/device-management/admin-bootstrap/request",
                json={},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 503)
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone())
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_session_admin WHERE id=1"
        ).fetchone())

    def test_initial_admin_otp_resend_is_rate_limited(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)

        class MailResponse:
            def raise_for_status(self):
                return None

        with patch.multiple(
            jarvis_app,
            BREVO_API_KEY="test-key",
            BREVO_SENDER_EMAIL="sender@example.invalid",
            BREVO_SENDER_NAME="JARVIS Test",
            JARVIS_RECOVERY_EMAIL="recovery@example.invalid",
        ), patch.object(jarvis_app.requests, "post", return_value=MailResponse()) as send:
            first = self.client.post(
                "/api/device-management/admin-bootstrap/request",
                json={},
                headers=self._same_origin(),
            )
            self.assertEqual(first.status_code, 200)
            stored_before = self.connection.execute(
                "SELECT code_hash,last_sent_at FROM jarvis_admin_transfer_otp WHERE id=1"
            ).fetchone()

            second = self.client.post(
                "/api/device-management/admin-bootstrap/request",
                json={},
                headers=self._same_origin(),
            )
            self.assertEqual(second.status_code, 409)
            self.assertEqual(send.call_count, 1)

        stored_after = self.connection.execute(
            "SELECT code_hash,last_sent_at FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone()
        self.assertEqual(stored_after["code_hash"], stored_before["code_hash"])
        self.assertEqual(stored_after["last_sent_at"], stored_before["last_sent_at"])

    def test_initial_admin_claim_rejects_wrong_and_expired_codes(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        now = jarvis_app.unix_time()
        valid_code = "123456"
        valid_digest = jarvis_app._device_secret_hash("admin-transfer-otp", valid_code)
        self.connection.execute(
            """INSERT INTO jarvis_admin_transfer_otp
               (id,code_hash,target_token_hash,requester_token_hash,expires_at,attempts,last_sent_at)
               VALUES (1,?,?,?,?,0,?)""",
            [valid_digest,self.normal_hash,self.normal_hash,now+300,now],
        )

        wrong = self.client.post(
            "/api/device-management/admin-bootstrap/verify",
            json={"otp":"654321"},
            headers=self._same_origin(),
        )
        self.assertEqual(wrong.status_code, 401)
        attempts = self.connection.execute(
            "SELECT attempts FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone()
        self.assertEqual(attempts["attempts"], 1)

        self.connection.execute(
            "UPDATE jarvis_admin_transfer_otp SET expires_at=? WHERE id=1",
            [now-1],
        )
        expired = self.client.post(
            "/api/device-management/admin-bootstrap/verify",
            json={"otp":valid_code},
            headers=self._same_origin(),
        )
        self.assertEqual(expired.status_code, 401)
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_session_admin WHERE id=1"
        ).fetchone())

    def test_initial_admin_claim_locks_out_after_maximum_wrong_codes(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        now = jarvis_app.unix_time()
        valid_code = "123456"
        digest = jarvis_app._device_secret_hash("admin-transfer-otp", valid_code)
        self.connection.execute(
            """INSERT INTO jarvis_admin_transfer_otp
               (id,code_hash,target_token_hash,requester_token_hash,expires_at,attempts,last_sent_at)
               VALUES (1,?,?,?,?,0,?)""",
            [digest,self.normal_hash,self.normal_hash,now+300,now],
        )

        for attempt in range(jarvis_app.OTP_MAX_ATTEMPTS):
            response = self.client.post(
                "/api/device-management/admin-bootstrap/verify",
                json={"otp":"000000"},
                headers=self._same_origin(),
            )
            self.assertEqual(response.status_code, 401, f"wrong code attempt {attempt + 1}")

        locked = self.connection.execute(
            "SELECT attempts FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone()
        self.assertEqual(locked["attempts"], jarvis_app.OTP_MAX_ATTEMPTS)

        correct_after_lockout = self.client.post(
            "/api/device-management/admin-bootstrap/verify",
            json={"otp":valid_code},
            headers=self._same_origin(),
        )
        self.assertEqual(correct_after_lockout.status_code, 401)
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_session_admin WHERE id=1"
        ).fetchone())

    def test_initial_admin_bootstrap_rejects_cross_origin_requests(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        response = self.client.post(
            "/api/device-management/admin-bootstrap/request",
            json={},
            headers={"Origin":"https://attacker.example"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone())

    def test_initial_admin_claim_code_cannot_be_used_from_another_session(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        now = jarvis_app.unix_time()
        code = "123456"
        digest = jarvis_app._device_secret_hash("admin-transfer-otp", code)
        self.connection.execute(
            """INSERT INTO jarvis_admin_transfer_otp
               (id,code_hash,target_token_hash,requester_token_hash,expires_at,attempts,last_sent_at)
               VALUES (1,?,?,?,?,0,?)""",
            [digest,self.normal_hash,self.normal_hash,now+300,now],
        )

        self._authenticate(self.admin_token)
        response = self.client.post(
            "/api/device-management/admin-bootstrap/verify",
            json={"otp":code},
            headers=self._same_origin(),
        )
        self.assertEqual(response.status_code, 401)
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_session_admin WHERE id=1"
        ).fetchone())

    def test_initial_admin_claim_cannot_replace_an_existing_admin(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        now = jarvis_app.unix_time()
        code = "123456"
        digest = jarvis_app._device_secret_hash("admin-transfer-otp", code)
        self.connection.execute(
            """INSERT INTO jarvis_admin_transfer_otp
               (id,code_hash,target_token_hash,requester_token_hash,expires_at,attempts,last_sent_at)
               VALUES (1,?,?,?,?,0,?)""",
            [digest,self.normal_hash,self.normal_hash,now+300,now],
        )
        self.connection.execute(
            "INSERT INTO jarvis_session_admin (id,token_hash,assigned_at) VALUES (1,?,?)",
            [self.admin_hash, now],
        )
        response = self.client.post(
            "/api/device-management/admin-bootstrap/verify",
            json={"otp": code},
            headers=self._same_origin(),
        )
        self.assertEqual(response.status_code, 409)
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id = 1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.admin_hash)

    def test_transfer_otp_request_rechecks_admin_role_atomically(self):
        self._authenticate(self.admin_token)
        original_hash_function = jarvis_app._device_secret_hash

        def transfer_admin_before_otp_reservation(purpose, value):
            digest = original_hash_function(purpose, value)
            self.connection.execute(
                "UPDATE jarvis_session_admin SET token_hash = ? WHERE id = 1",
                [self.normal_hash],
            )
            return digest

        with patch.object(
            jarvis_app, "_device_secret_hash",
            side_effect=transfer_admin_before_otp_reservation,
        ), patch.object(jarvis_app.requests, "post") as send:
            response = self.client.post(
                "/api/device-management/admin-transfer/request",
                json={"target_session_ref": self.normal_hash},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 429)
        send.assert_not_called()
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id = 1"
        ).fetchone())
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id = 1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.normal_hash)

    def test_admin_transfer_rechecks_requester_session_at_atomic_update(self):
        self._authenticate(self.admin_token)
        now = jarvis_app.unix_time()
        code = "123456"
        digest = jarvis_app._device_secret_hash("admin-transfer-otp", code)
        self.connection.execute(
            """INSERT INTO jarvis_admin_transfer_otp
               (id,code_hash,target_token_hash,requester_token_hash,expires_at,attempts,last_sent_at)
               VALUES (1,?,?,?,?,0,?)""",
            [digest,self.normal_hash,self.admin_hash,now+300,now],
        )

        original_hash_function = jarvis_app._device_secret_hash

        def revoke_requester_after_otp_read(purpose, value):
            result = original_hash_function(purpose, value)
            self.connection.execute(
                "UPDATE jarvis_sessions SET revoked_at=? WHERE token_hash=?",
                [jarvis_app.unix_time(), self.admin_hash],
            )
            return result

        with patch.object(
            jarvis_app, "_device_secret_hash",
            side_effect=revoke_requester_after_otp_read,
        ):
            response = self.client.post(
                "/api/device-management/admin-transfer/verify",
                json={"otp":code},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 409)
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id=1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.admin_hash)
        requester = self.connection.execute(
            "SELECT revoked_at FROM jarvis_sessions WHERE token_hash=?",
            [self.admin_hash],
        ).fetchone()
        self.assertIsNotNone(requester["revoked_at"])

    def test_admin_transfer_rechecks_target_session_at_atomic_update(self):
        self._authenticate(self.admin_token)
        now = jarvis_app.unix_time()
        code = "123456"
        digest = jarvis_app._device_secret_hash("admin-transfer-otp", code)
        self.connection.execute(
            """INSERT INTO jarvis_admin_transfer_otp
               (id,code_hash,target_token_hash,requester_token_hash,expires_at,attempts,last_sent_at)
               VALUES (1,?,?,?,?,0,?)""",
            [digest,self.normal_hash,self.admin_hash,now+300,now],
        )

        original_hash_function = jarvis_app._device_secret_hash

        def revoke_target_after_otp_read(purpose, value):
            result = original_hash_function(purpose, value)
            self.connection.execute(
                "UPDATE jarvis_sessions SET revoked_at=? WHERE token_hash=?",
                [jarvis_app.unix_time(), self.normal_hash],
            )
            return result

        with patch.object(
            jarvis_app, "_device_secret_hash",
            side_effect=revoke_target_after_otp_read,
        ):
            response = self.client.post(
                "/api/device-management/admin-transfer/verify",
                json={"otp":code},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 409)
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id=1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.admin_hash)
        target = self.connection.execute(
            "SELECT revoked_at FROM jarvis_sessions WHERE token_hash=?",
            [self.normal_hash],
        ).fetchone()
        self.assertIsNotNone(target["revoked_at"])

    def test_admin_transfer_is_single_use_and_resend_is_rate_limited(self):
        self._authenticate(self.admin_token)
        class MailResponse:
            def raise_for_status(self):
                return None

        with patch.multiple(
            jarvis_app,
            BREVO_API_KEY="test-key",
            BREVO_SENDER_EMAIL="sender@example.invalid",
            BREVO_SENDER_NAME="JARVIS Test",
            JARVIS_RECOVERY_EMAIL="recovery@example.invalid",
        ), patch.object(jarvis_app.requests, "post", return_value=MailResponse()) as send:
            first = self.client.post(
                "/api/device-management/admin-transfer/request",
                json={"target_session_ref": self.normal_hash},
                headers=self._same_origin(),
            )
            self.assertEqual(first.status_code, 200)
            code_match = re.search(r"Verification code: ([0-9]{6})", send.call_args.kwargs["json"]["textContent"])
            self.assertIsNotNone(code_match)

            second = self.client.post(
                "/api/device-management/admin-transfer/request",
                json={"target_session_ref": self.normal_hash},
                headers=self._same_origin(),
            )
            self.assertEqual(second.status_code, 429)
            self.assertEqual(send.call_count, 1)

        verified = self.client.post(
            "/api/device-management/admin-transfer/verify",
            json={"otp": code_match.group(1)},
            headers=self._same_origin(),
        )
        self.assertEqual(verified.status_code, 200)
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id = 1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.normal_hash)
        remaining_otp = self.connection.execute(
            "SELECT id FROM jarvis_admin_transfer_otp WHERE id = 1"
        ).fetchone()
        self.assertIsNone(remaining_otp)

        replay = self.client.post(
            "/api/device-management/admin-transfer/verify",
            json={"otp": code_match.group(1)},
            headers=self._same_origin(),
        )
        self.assertEqual(replay.status_code, 403)


    def test_initial_admin_claim_rechecks_auth_epoch_at_atomic_claim(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        now = jarvis_app.unix_time()
        code = "123456"
        digest = jarvis_app._device_secret_hash("admin-transfer-otp", code)
        self.connection.execute(
            """INSERT INTO jarvis_admin_transfer_otp
               (id,code_hash,target_token_hash,requester_token_hash,expires_at,attempts,last_sent_at)
               VALUES (1,?,?,?,?,0,?)""",
            [digest,self.normal_hash,self.normal_hash,now+300,now],
        )

        original_hash_function = jarvis_app._device_secret_hash

        def invalidate_auth_epoch_after_otp_read(purpose, value):
            result = original_hash_function(purpose, value)
            self.connection.execute(
                "UPDATE jarvis_security SET auth_epoch = auth_epoch + 1 WHERE id = 1"
            )
            return result

        with patch.object(
            jarvis_app, "_device_secret_hash",
            side_effect=invalidate_auth_epoch_after_otp_read,
        ):
            response = self.client.post(
                "/api/device-management/admin-bootstrap/verify",
                json={"otp":code},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 409)
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_session_admin WHERE id=1"
        ).fetchone())
        self.assertIsNotNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone())

    def test_initial_admin_request_requires_recovery_email_configuration(self):
        self.connection.execute("DELETE FROM jarvis_session_admin WHERE id = 1")
        self._authenticate(self.normal_token)
        with patch.multiple(
            jarvis_app,
            BREVO_API_KEY="",
            BREVO_SENDER_EMAIL="",
            BREVO_SENDER_NAME="",
            JARVIS_RECOVERY_EMAIL="",
        ), patch.object(jarvis_app.requests, "post") as send:
            response = self.client.post(
                "/api/device-management/admin-bootstrap/request",
                json={},
                headers=self._same_origin(),
            )

        self.assertEqual(response.status_code, 503)
        send.assert_not_called()
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM jarvis_admin_transfer_otp WHERE id=1"
        ).fetchone())


    def test_admin_can_list_active_authenticated_sessions(self):
        self._authenticate(self.admin_token)
        response = self.client.get("/api/device-management/sessions")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        sessions = {item["session_ref"]: item for item in payload["sessions"]}
        self.assertIn(self.admin_hash, sessions)
        self.assertIn(self.normal_hash, sessions)
        self.assertTrue(sessions[self.admin_hash]["is_admin"])
        self.assertTrue(sessions[self.admin_hash]["is_current"])
        self.assertFalse(sessions[self.normal_hash]["is_admin"])

    def test_admin_cannot_revoke_its_own_active_session(self):
        self._authenticate(self.admin_token)
        response = self.client.delete(
            f"/api/device-management/sessions/{self.admin_hash}",
            headers=self._same_origin(),
        )
        self.assertEqual(response.status_code, 403)
        row = self.connection.execute(
            "SELECT revoked_at FROM jarvis_sessions WHERE token_hash = ?",
            [self.admin_hash],
        ).fetchone()
        self.assertIsNone(row["revoked_at"])
        admin = self.connection.execute(
            "SELECT token_hash FROM jarvis_session_admin WHERE id = 1"
        ).fetchone()
        self.assertEqual(admin["token_hash"], self.admin_hash)


if __name__ == "__main__":
    unittest.main()
