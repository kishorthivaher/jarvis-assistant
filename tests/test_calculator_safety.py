"""Regression tests for the safe arithmetic evaluator."""

import os
import unittest
from unittest.mock import patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-calculator-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class SafeCalculatorTests(unittest.TestCase):

    def test_calculates_basic_and_decimal_expressions(self):
        self.assertEqual(jarvis_app.safe_calculate("12 + 3 * 4"), 24)
        self.assertEqual(jarvis_app.safe_calculate("7.5 / 2"), 3.75)

    def test_rejects_complex_power_results(self):
        with self.assertRaises(ValueError):
            jarvis_app.safe_calculate("(-1)**0.5")

    def test_rejects_non_finite_or_zero_division_results(self):
        with self.assertRaises(ZeroDivisionError):
            jarvis_app.safe_calculate("1.0 / 0.0")

    def test_rejects_extreme_results(self):
        with self.assertRaises(ValueError):
            jarvis_app.safe_calculate("99**51")

    def test_rejects_expressions_over_length_limit(self):
        with self.assertRaisesRegex(ValueError, "too long"):
            jarvis_app.safe_calculate("1+" * 130 + "1")

    def test_rejects_expressions_over_ast_complexity_limit(self):
        with self.assertRaisesRegex(ValueError, "too complex"):
            jarvis_app.safe_calculate("+".join(["1"] * 70))

    def test_rejects_non_string_input(self):
        with self.assertRaises(ValueError):
            jarvis_app.safe_calculate(None)

    def test_command_does_not_return_complex_result(self):
        self.assertIsNone(jarvis_app.calculator_command("calculate (-1)**0.5"))


if __name__ == "__main__":
    unittest.main()
