
"""Tests for JARVIS authentication module."""

import unittest
from unittest.mock import MagicMock

from security.auth import JarvisAuth


class JarvisAuthTests(unittest.TestCase):

    def setUp(self):
        self.db = MagicMock()

        self.auth = JarvisAuth(
            db=self.db,
            secret_key="test-secret-key",
            initial_pin="123456",
            email_sender=MagicMock(),
        )

    def test_status(self):
        status = self.auth.get_status()

        self.assertTrue(status["ready"])
        self.assertTrue(status["pin_configured"])
        self.assertTrue(status["recovery_configured"])

    def test_hash_pin(self):
        salt = "a" * 32

        hashed = self.auth.hash_pin("123456", salt)

        self.assertIsInstance(hashed, str)
        self.assertEqual(len(hashed), 64)

    def test_hash_pin_rejects_invalid_pin(self):
        with self.assertRaises(ValueError):
            self.auth.hash_pin("12345", "a" * 32)

    def test_verify_pin_success(self):
        salt = "a" * 32
        expected_hash = self.auth.hash_pin("123456", salt)

        self.db.execute.return_value.fetchone.return_value = {
            "pin_salt": salt,
            "pin_hash": expected_hash,
        }

        self.assertTrue(self.auth.verify_pin("123456"))

    def test_verify_pin_failure(self):
        salt = "a" * 32
        expected_hash = self.auth.hash_pin("654321", salt)

        self.db.execute.return_value.fetchone.return_value = {
            "pin_salt": salt,
            "pin_hash": expected_hash,
        }

        self.assertFalse(self.auth.verify_pin("123456"))

    def test_verify_pin_rejects_invalid_format(self):
        self.assertFalse(self.auth.verify_pin("12345"))
        self.assertFalse(self.auth.verify_pin("abcdef"))

    def test_update_pin_success(self):
        stored_pin = {}

        def mock_execute(query, params=None):
            if "UPDATE jarvis_security" in query:
                stored_pin["pin_salt"] = params[0]
                stored_pin["pin_hash"] = params[1]
                stored_pin["auth_epoch"] = stored_pin.get("auth_epoch", 1) + 1
                return MagicMock()

            if "SELECT pin_salt, pin_hash" in query:
                result = MagicMock()
                result.fetchone.return_value = stored_pin.copy()
                return result

            return MagicMock()

        self.db.execute.side_effect = mock_execute

        self.assertTrue(self.auth.update_pin("654321"))

        self.assertEqual(self.db.execute.call_count, 2)
        update_sql = self.db.execute.call_args_list[0].args[0]
        self.assertIn("auth_epoch = auth_epoch + 1", update_sql)
        self.assertEqual(stored_pin["auth_epoch"], 2)
        self.assertTrue(self.auth.verify_pin("654321"))
        self.assertFalse(self.auth.verify_pin("123456"))

    def test_update_pin_verification_failure(self):
        responses = [
            MagicMock(),
            MagicMock(),
        ]
        responses[1].fetchone.return_value = None
        self.db.execute.side_effect = responses

        self.assertFalse(self.auth.update_pin("654321"))

    def test_update_pin_database_error(self):
        self.db.execute.side_effect = RuntimeError(
            "Database update failed"
        )

        self.assertFalse(self.auth.update_pin("654321"))

    def test_update_pin_rejects_invalid_format(self):
        self.assertFalse(self.auth.update_pin("123"))
        self.assertFalse(self.auth.update_pin("abcdef"))

        self.db.execute.assert_not_called()

    def test_client_ip_key_is_hashed(self):
        key = self.auth.client_ip_key("127.0.0.1")

        self.assertIsInstance(key, str)
        self.assertEqual(len(key), 64)
        self.assertNotEqual(key, "127.0.0.1")

    def test_otp_digest(self):
        digest = self.auth.otp_digest("123456")

        self.assertIsInstance(digest, str)
        self.assertEqual(len(digest), 64)

    def test_otp_digest_is_consistent(self):
        first = self.auth.otp_digest("123456")
        second = self.auth.otp_digest("123456")

        self.assertEqual(first, second)

    def test_verify_otp_rejects_invalid_format(self):
        self.assertFalse(self.auth.verify_otp_code("123"))
        self.assertFalse(self.auth.verify_otp_code("abcdef"))

        self.db.execute.assert_not_called()

    def test_verify_otp_when_no_otp_exists(self):
        self.db.execute.return_value.fetchone.return_value = None

        self.assertFalse(self.auth.verify_otp_code("123456"))

    def test_wrong_otp_increment_is_bound_to_the_selected_code(self):
        selected_hash = self.auth.otp_digest("123456")
        self.db.execute.return_value.fetchone.return_value = {
            "code_hash": selected_hash
        }

        self.assertFalse(self.auth.verify_otp_code("654321"))

        update_call = self.db.execute.call_args_list[1]
        self.assertIn("code_hash = ?", update_call.args[0])
        self.assertEqual(
            update_call.args[1],
            [selected_hash, self.auth._now(), self.auth.otp_max_attempts],
        )

    def test_initialize_pin_when_already_exists(self):
        self.db.execute.return_value.fetchone.return_value = {
            "id": 1
        }

        self.assertTrue(self.auth.initialize_first_pin())

    def test_initialize_pin_uses_conflict_safe_insert(self):
        self.db.execute.return_value.fetchone.return_value = {"id": 1}

        self.assertTrue(self.auth.initialize_first_pin())

        insert_sql = self.db.execute.call_args_list[0].args[0]
        self.assertIn("ON CONFLICT(id) DO NOTHING", insert_sql)
        self.assertEqual(self.db.execute.call_count, 2)

    def test_initialize_pin_fails_when_row_is_not_created(self):
        self.db.execute.return_value.fetchone.return_value = None

        self.assertFalse(self.auth.initialize_first_pin())

    def test_missing_secret_key_status(self):
        auth = JarvisAuth(
            db=self.db,
            secret_key="",
            initial_pin="123456",
        )

        self.assertFalse(auth.get_status()["ready"])

    def test_recovery_without_email_sender(self):
        auth = JarvisAuth(
            db=self.db,
            secret_key="test-secret-key",
            initial_pin="123456",
        )

        success, message = auth.create_and_send_otp()

        self.assertFalse(success)
        self.assertIn("not configured", message)

    def test_otp_resend_cooldown_is_enforced_atomically(self):
        self.db.execute.return_value.fetchone.return_value = None

        success, message = self.auth.create_and_send_otp()

        self.assertFalse(success)
        self.assertIn("wait", message.lower())
        sql = self.db.execute.call_args.args[0]
        self.assertIn("ON CONFLICT(id)", sql)
        self.assertIn("WHERE jarvis_otp.last_sent_at <= ?", sql)
        self.assertIn("RETURNING id", sql)

    def test_failed_otp_email_removes_only_the_reserved_code(self):
        self.db.execute.side_effect = [
            MagicMock(fetchone=MagicMock(return_value={"id": 1})),
            MagicMock(),
        ]
        self.auth.email_sender.side_effect = RuntimeError("mail unavailable")

        success, message = self.auth.create_and_send_otp()

        self.assertFalse(success)
        self.assertIn("delivery failed", message.lower())
        cleanup_sql, cleanup_params = self.db.execute.call_args_list[1].args
        self.assertIn("code_hash = ?", cleanup_sql)
        self.assertEqual(len(cleanup_params), 1)


if __name__ == "__main__":
    unittest.main()
