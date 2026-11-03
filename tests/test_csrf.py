"""Unit tests for session-bound CSRF token validation."""

import unittest

from security.csrf import csrf_token_is_valid


class CsrfTokenTests(unittest.TestCase):
    def test_matching_tokens_are_accepted(self):
        token = "a" * 43
        self.assertTrue(csrf_token_is_valid(token, token))

    def test_mismatched_tokens_are_rejected(self):
        self.assertFalse(csrf_token_is_valid("a" * 43, "b" * 43))

    def test_missing_or_empty_tokens_are_rejected(self):
        for expected, supplied in (
            (None, "a" * 43),
            ("a" * 43, None),
            ("", "a" * 43),
            ("a" * 43, ""),
        ):
            with self.subTest(expected=expected, supplied=supplied):
                self.assertFalse(csrf_token_is_valid(expected, supplied))

    def test_non_ascii_tokens_are_rejected_without_error(self):
        self.assertFalse(csrf_token_is_valid("a" * 43, "é" * 43))
        self.assertFalse(csrf_token_is_valid("é" * 43, "é" * 43))

    def test_non_string_tokens_are_rejected(self):
        for expected, supplied in (
            (123, "123"),
            ("123", 123),
            ([], []),
            ({}, {}),
        ):
            with self.subTest(expected=expected, supplied=supplied):
                self.assertFalse(csrf_token_is_valid(expected, supplied))


if __name__ == "__main__":
    unittest.main()
