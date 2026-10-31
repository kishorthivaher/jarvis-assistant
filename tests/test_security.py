
"""Additional security and permission tests for JARVIS."""

import unittest

from security.permissions import (
    PAYMENT_ACTIONS,
    FILE_ACTIONS,
    requires_confirmation,
    can_execute,
)


class PaymentSecurityTests(unittest.TestCase):

    def test_all_payment_actions_require_confirmation(self):
        for action in PAYMENT_ACTIONS:
            with self.subTest(action=action):
                self.assertTrue(
                    requires_confirmation(action, True)
                )

    def test_no_payment_without_confirmation(self):
        for action in PAYMENT_ACTIONS:
            with self.subTest(action=action):
                self.assertFalse(
                    can_execute(action, True, False)
                )

    def test_payment_allowed_after_confirmation(self):
        for action in PAYMENT_ACTIONS:
            with self.subTest(action=action):
                self.assertTrue(
                    can_execute(action, True, True)
                )


class FileSecurityTests(unittest.TestCase):

    def test_file_actions_require_explicit_command(self):
        for action in FILE_ACTIONS:
            with self.subTest(action=action):
                self.assertTrue(
                    requires_confirmation(action, False)
                )

    def test_file_actions_blocked_without_explicit_command(self):
        for action in FILE_ACTIONS:
            with self.subTest(action=action):
                self.assertFalse(
                    can_execute(action, False)
                )

    def test_file_actions_allowed_with_explicit_command(self):
        for action in FILE_ACTIONS:
            with self.subTest(action=action):
                self.assertTrue(
                    can_execute(action, True)
                )


class UnknownActionTests(unittest.TestCase):

    def test_unknown_action_is_blocked(self):
        self.assertFalse(
            can_execute("unknown_action", True, True)
        )

    def test_unknown_action_requires_confirmation(self):
        self.assertTrue(
            requires_confirmation("unknown_action", True)
        )


if __name__ == "__main__":
    unittest.main()
