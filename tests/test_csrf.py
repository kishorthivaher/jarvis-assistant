"""Unit tests for session-bound CSRF token validation."""

import unittest

from security.csrf import (
    csrf_token_is_valid,
    csrf_request_requires_token,
    same_origin_request_is_valid,
)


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

    def test_csrf_required_only_for_browser_unsafe_methods(self):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            self.assertTrue(csrf_request_requires_token(method, "/api/chat"))
            self.assertFalse(
                csrf_request_requires_token(method, "/api/device-agent/heartbeat")
            )
        for method in ("GET", "HEAD", "OPTIONS"):
            self.assertFalse(csrf_request_requires_token(method, "/api/chat"))

    def test_same_origin_request_is_accepted(self):
        self.assertTrue(same_origin_request_is_valid(
            "https://jarvis.example", "jarvis.example", "https", "same-origin"
        ))

    def test_cross_origin_and_missing_origin_are_rejected(self):
        for origin in (
            None,
            "",
            "https://evil.example",
            "http://jarvis.example",
            "https://jarvis.example/path",
            "https://user@jarvis.example",
            "https://jarvis.example?x=1",
            "not-a-url",
        ):
            with self.subTest(origin=origin):
                self.assertFalse(same_origin_request_is_valid(
                    origin, "jarvis.example", "https", "same-origin"
                ))

    def test_cross_site_fetch_metadata_is_rejected(self):
        self.assertFalse(same_origin_request_is_valid(
            "https://jarvis.example", "jarvis.example", "https", "cross-site"
        ))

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
