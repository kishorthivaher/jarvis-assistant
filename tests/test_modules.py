"""Basic JARVIS module tests."""

import unittest

from tools.calculator import calculate
from security.permissions import (
    requires_confirmation,
    can_execute,
)


class CalculatorTests(unittest.TestCase):

    def test_addition(self):
        self.assertEqual(calculate("10 + 20"), 30)

    def test_multiplication(self):
        self.assertEqual(calculate("5 * 6"), 30)

    def test_power(self):
        self.assertEqual(calculate("2 ** 3"), 8)

    def test_invalid_expression(self):
        with self.assertRaises(ValueError):
            calculate("import os")


class PermissionTests(unittest.TestCase):

    def test_payment_requires_confirmation(self):
        self.assertTrue(
            requires_confirmation("make_payment", True)
        )

    def test_payment_blocked_without_approval(self):
        self.assertFalse(
            can_execute("make_payment", True, False)
        )

    def test_payment_allowed_with_approval(self):
        self.assertTrue(
            can_execute("make_payment", True, True)
        )

    def test_file_action_requires_explicit_command(self):
        self.assertTrue(
            requires_confirmation("delete_file", False)
        )

    def test_explicit_file_command_allowed(self):
        self.assertTrue(
            can_execute("create_file", True)
        )

    def test_unknown_action_blocked(self):
        self.assertFalse(
            can_execute("unknown_action", True)
        )


if __name__ == "__main__":
    unittest.main()
