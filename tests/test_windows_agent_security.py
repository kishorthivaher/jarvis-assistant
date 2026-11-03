"""Security-focused unit tests for the Windows background agent."""

import os
import sys
import types
import unittest
from unittest.mock import patch

from agents.windows import jarvis_agent


class WindowsAgentSecurityTests(unittest.TestCase):
    def test_requires_configured_server_url(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "Set JARVIS_BASE_URL"):
                jarvis_agent.base_url_from_environment()

    def test_requires_https_for_non_local_server(self):
        with patch.dict(os.environ, {"JARVIS_BASE_URL": "http://jarvis.example.com"}):
            with self.assertRaisesRegex(RuntimeError, "must use HTTPS"):
                jarvis_agent.base_url_from_environment()

    def test_allows_https_and_removes_trailing_slash(self):
        with patch.dict(os.environ, {"JARVIS_BASE_URL": "https://jarvis.example.com/"}):
            self.assertEqual(
                jarvis_agent.base_url_from_environment(),
                "https://jarvis.example.com",
            )

    def test_allows_http_only_for_loopback(self):
        with patch.dict(os.environ, {"JARVIS_BASE_URL": "http://127.0.0.1:5000/"}):
            self.assertEqual(
                jarvis_agent.base_url_from_environment(),
                "http://127.0.0.1:5000",
            )

    def test_rejects_url_credentials_query_and_fragment(self):
        invalid_urls = (
            "https://user:password@jarvis.example.com",
            "https://jarvis.example.com?token=secret",
            "https://jarvis.example.com#fragment",
        )
        for url in invalid_urls:
            with self.subTest(url=url):
                with patch.dict(os.environ, {"JARVIS_BASE_URL": url}):
                    with self.assertRaisesRegex(RuntimeError, "invalid"):
                        jarvis_agent.base_url_from_environment()

    def test_redirect_responses_are_rejected(self):
        class RedirectResponse:
            status_code = 302

            def raise_for_status(self):
                # requests.Response.raise_for_status does not reject 3xx.
                return None

        with self.assertRaisesRegex(RuntimeError, "unexpected redirect"):
            jarvis_agent.require_success_response(RedirectResponse())

    def test_success_response_accepts_2xx(self):
        class SuccessResponse:
            status_code = 204

            def raise_for_status(self):
                return None

        jarvis_agent.require_success_response(SuccessResponse())

    def test_reconnect_backoff_is_bounded(self):
        delay = jarvis_agent.HEARTBEAT_SECONDS
        observed = []
        for _ in range(5):
            delay = jarvis_agent.next_reconnect_delay(delay)
            observed.append(delay)
        self.assertEqual(observed, [120, 240, 300, 300, 300])

    def test_reconnect_backoff_rejects_invalid_values(self):
        for value in (0, -1, 59, True, 60.0, "60"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    jarvis_agent.next_reconnect_delay(value)

    def test_refuses_pairing_when_keyring_is_missing(self):
        with patch("agents.windows.jarvis_agent.sys.platform", "win32"):
            with patch.dict(sys.modules, {"keyring": None}):
                with self.assertRaisesRegex(RuntimeError, "Install the Windows agent requirements"):
                    jarvis_agent.require_windows_credential_store()

    def test_refuses_non_windows_credential_backend(self):
        backend = type(
            "UnsafeBackend",
            (),
            {"__module__": "keyring.backends.fail"},
        )()
        fake_keyring = types.SimpleNamespace(get_keyring=lambda: backend)
        with patch("agents.windows.jarvis_agent.sys.platform", "win32"):
            with patch.dict(sys.modules, {"keyring": fake_keyring}):
                with self.assertRaisesRegex(RuntimeError, "Refusing to store"):
                    jarvis_agent.require_windows_credential_store()

    def test_refuses_windows_agent_on_non_windows_platform(self):
        fake_keyring = types.SimpleNamespace(get_keyring=lambda: object())
        with patch("agents.windows.jarvis_agent.sys.platform", "linux"):
            with patch.dict(sys.modules, {"keyring": fake_keyring}):
                with self.assertRaisesRegex(RuntimeError, "must run on Windows"):
                    jarvis_agent.require_windows_credential_store()

    def test_remote_execution_is_opt_in(self):
        for value in ("", "0", "false", "no", "off", "unexpected"):
            with self.subTest(value=value):
                with patch.dict(os.environ, {"JARVIS_ENABLE_REMOTE_EXECUTION": value}):
                    self.assertFalse(jarvis_agent.remote_execution_opted_in())

    def test_remote_execution_accepts_explicit_true_values(self):
        for value in ("1", "true", "yes", "on"):
            with self.subTest(value=value):
                with patch.dict(os.environ, {"JARVIS_ENABLE_REMOTE_EXECUTION": value}):
                    self.assertTrue(jarvis_agent.remote_execution_opted_in())


if __name__ == "__main__":
    unittest.main()
