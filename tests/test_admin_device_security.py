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

    def test_otp_resend_cooldown_is_atomic(self):
        source = route_source("request_admin_transfer")
        self.assertIn("ON CONFLICT(id) DO UPDATE SET", source)
        self.assertIn("WHERE jarvis_admin_transfer_otp.last_sent_at <= ?", source)
        self.assertIn("RETURNING id", source)
        self.assertIn("if not claimed:", source)


if __name__ == "__main__":
    unittest.main()
