"""Regression guards for Admin Device session-management authorization.

These structural checks complement endpoint-level tests and ensure the server-side
authorization predicates remain present in the sensitive route implementations.
"""
import ast
import pathlib
import unittest


APP_PATH = pathlib.Path(__file__).resolve().parents[1] / "app.py"


def route_source(function_name):
    source = APP_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == function_name:
            return ast.get_source_segment(source, node)
    raise AssertionError(f"Missing route function: {function_name}")


class AdminDeviceSecuritySourceTests(unittest.TestCase):
    def test_session_inventory_requires_current_admin(self):
        source = route_source("list_authenticated_sessions")
        self.assertIn("jarvis_session_admin", source)
        self.assertIn("hmac.compare_digest", source)
        self.assertIn("Only the current Admin Device can view", source)
        self.assertIn("}), 403", source)

    def test_session_revocation_requires_current_admin(self):
        source = route_source("revoke_authenticated_session")
        self.assertIn("jarvis_session_admin", source)
        self.assertIn("hmac.compare_digest", source)
        self.assertIn("Only the current Admin Device can revoke", source)
        self.assertIn("AND EXISTS", source)
        self.assertIn("WHERE id = 1 AND token_hash = ?", source)

    def test_initial_admin_claim_requires_recovery_email_verification(self):
        source = route_source("auth_login")
        self.assertNotIn("INSERT INTO jarvis_session_admin", source)
        request_source = route_source("request_initial_admin_claim")
        self.assertIn("jarvis_admin_transfer_otp", request_source)
        self.assertIn("SELECT 1, ?", request_source)
        self.assertIn("NOT EXISTS (SELECT 1 FROM jarvis_session_admin", request_source)
        verify_source = route_source("verify_initial_admin_claim")
        self.assertIn("INSERT INTO jarvis_session_admin", verify_source)
        self.assertIn("otp.code_hash=?", verify_source)
        self.assertIn("otp.requester_token_hash=?", verify_source)
        self.assertIn("otp.target_token_hash=?", verify_source)
        self.assertIn("ON CONFLICT(id) DO NOTHING", verify_source)
        self.assertIn("RETURNING token_hash", verify_source)

    def test_initial_admin_otp_reservation_rechecks_live_session_atomically(self):
        source = route_source("request_initial_admin_claim")
        self.assertIn("JOIN jarvis_security sec ON sec.id=1 AND sec.auth_epoch=s.auth_epoch", source)
        self.assertIn("s.revoked_at IS NULL", source)
        self.assertIn("s.expires_at>?", source)
        self.assertIn("excluded.requester_token_hash", source)

    def test_initial_admin_claim_rechecks_live_session_and_origin_atomically(self):
        source = route_source("verify_initial_admin_claim")
        self.assertIn("_same_origin_device_request()", source)
        self.assertIn("JOIN jarvis_security sec ON sec.id=1 AND sec.auth_epoch=s.auth_epoch", source)
        self.assertIn("s.revoked_at IS NULL", source)
        self.assertIn("s.expires_at>?", source)
        self.assertIn("otp.attempts<?", source)
        self.assertIn("ON CONFLICT(id) DO NOTHING", source)

    def test_transfer_otp_issue_rechecks_admin_and_both_sessions_atomically(self):
        source = route_source("request_admin_transfer")
        self.assertIn("INSERT INTO jarvis_admin_transfer_otp", source)
        self.assertIn("WHERE EXISTS (", source)
        self.assertIn("FROM jarvis_session_admin", source)
        self.assertIn("token_hash=excluded.requester_token_hash", source)
        self.assertIn("requester.revoked_at IS NULL", source)
        self.assertIn("target.revoked_at IS NULL", source)
        self.assertIn("sec.auth_epoch=requester.auth_epoch", source)
        self.assertIn("sec.auth_epoch=target.auth_epoch", source)
        self.assertIn("RETURNING id", source)

    def test_admin_otp_resend_controls_reenable_after_cooldown(self):
        source = (APP_PATH.parent / "static" / "js" / "device-control.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("function scheduleOtpResend(button, label, seconds = 60)", source)
        self.assertIn("window.setTimeout", source)
        self.assertIn("scheduleOtpResend(send, 'Resend email code')", source)
        self.assertIn("scheduleOtpResend(send, 'Resend verification code')", source)

    def test_admin_transfer_target_locks_after_otp_is_issued(self):
        source = (APP_PATH.parent / "static" / "js" / "device-control.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("select.disabled = true;", source)
        self.assertIn("server binds this OTP to the selected target session", source)

    def test_otp_resend_cooldown_is_atomic(self):
        source = route_source("request_admin_transfer")
        self.assertIn("ON CONFLICT(id) DO UPDATE SET", source)
        self.assertIn("WHERE jarvis_admin_transfer_otp.last_sent_at <= ?", source)
        self.assertIn("RETURNING id", source)
        self.assertIn("if not claimed:", source)

    def test_otp_verification_uses_current_code_in_atomic_admin_update(self):
        source = route_source("verify_admin_transfer")
        self.assertIn("otp.code_hash=?", source)
        self.assertIn("otp.requester_token_hash=?", source)
        self.assertIn("otp.target_token_hash=?", source)
        self.assertIn("otp.expires_at>?", source)
        self.assertIn("otp.attempts<?", source)
        self.assertIn("requester.revoked_at IS NULL", source)
        self.assertIn("requester.expires_at>?", source)
        self.assertIn("sec.auth_epoch=requester.auth_epoch", source)
        self.assertIn("DELETE FROM jarvis_admin_transfer_otp", source)


if __name__ == "__main__":
    unittest.main()
