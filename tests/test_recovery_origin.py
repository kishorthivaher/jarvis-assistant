"""Origin validation tests for the PIN recovery endpoint behind Render."""

import os
import unittest
from unittest.mock import patch
from csrf_test_client import csrf_test_client

try:
    with patch.dict(os.environ, {
        "SECRET_KEY": "jarvis-origin-test-secret",
        "JARVIS_SKIP_STARTUP": "1",
    }):
        import app as jarvis_app
except ModuleNotFoundError as error:
    if error.name == "flask":
        jarvis_app = None
    else:
        raise


@unittest.skipIf(jarvis_app is None, "Flask is required for recovery Origin tests")
class RecoveryOriginTests(unittest.TestCase):

    def setUp(self):
        self.client = csrf_test_client(jarvis_app.app)

    def test_render_accepts_https_origin_when_internal_request_scheme_is_http(self):
        with (
            patch.dict(os.environ, {"RENDER": "true"}),
            patch.object(
                jarvis_app, "create_and_send_otp",
                return_value=(True, "OTP email accepted."),
            ) as send_otp,
            patch.object(jarvis_app, "log_audit"),
        ):
            response = self.client.post(
                "/auth/forgot",
                headers={"Origin": "https://localhost"},
            )

        self.assertEqual(response.status_code, 200)
        send_otp.assert_called_once_with()

    def test_render_rejects_http_origin_for_https_service(self):
        with (
            patch.dict(os.environ, {"RENDER": "true"}),
            patch.object(jarvis_app, "create_and_send_otp") as send_otp,
        ):
            response = self.client.post(
                "/auth/forgot",
                headers={"Origin": "http://localhost"},
            )

        self.assertEqual(response.status_code, 403)
        send_otp.assert_not_called()

    def test_local_development_accepts_matching_http_origin(self):
        with (
            patch.dict(os.environ, {"RENDER": "false"}),
            patch.object(
                jarvis_app, "create_and_send_otp",
                return_value=(True, "OTP email accepted."),
            ) as send_otp,
            patch.object(jarvis_app, "log_audit"),
        ):
            response = self.client.post(
                "/auth/forgot",
                headers={"Origin": "http://localhost"},
            )

        self.assertEqual(response.status_code, 200)
        send_otp.assert_called_once_with()


    def test_cross_site_fetch_metadata_blocks_all_authentication_mutations(self):
        endpoints = (
            "/auth/login",
            "/auth/logout",
            "/auth/forgot",
            "/auth/verify-otp",
            "/auth/reset-pin",
        )
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                response = self.client.post(
                    endpoint,
                    json={},
                    headers={
                        "Origin": "https://attacker.example",
                        "Sec-Fetch-Site": "cross-site",
                    },
                )
                self.assertEqual(response.status_code, 403)
                self.assertIn(
                    "Cross-site authentication",
                    response.get_json()["message"],
                )

    def test_mismatched_origin_blocks_login_and_logout(self):
        for endpoint in ("/auth/login", "/auth/logout"):
            with self.subTest(endpoint=endpoint):
                response = self.client.post(
                    endpoint,
                    json={"pin": "123456"},
                    headers={"Origin": "https://attacker.example"},
                )
                self.assertEqual(response.status_code, 403)

    def test_missing_csrf_token_blocks_same_origin_login(self):
        response = self.client.post(
            "/auth/login",
            json={"pin": "123"},
            headers={"X-JARVIS-CSRF": ""},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("CSRF", response.get_json()["error"])

    def test_mismatched_csrf_token_blocks_same_origin_login(self):
        response = self.client.post(
            "/auth/login",
            json={"pin": "123"},
            headers={"X-JARVIS-CSRF": "attacker-controlled-token"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("CSRF", response.get_json()["error"])

    def test_same_origin_login_request_reaches_login_validation(self):
        with patch.dict(os.environ, {"RENDER": "false"}):
            response = self.client.post(
                "/auth/login",
                json={"pin": "123"},
                headers={"Origin": "http://localhost"},
            )
        self.assertEqual(response.status_code, 400)
        self.assertIn("6-digit PIN", response.get_json()["message"])


    def test_malformed_or_non_origin_header_is_rejected_without_server_error(self):
        origins = (
            "http://[",
            "http://localhost/path",
            "http://localhost?query=1",
            "http://user@localhost",
        )
        for origin in origins:
            with self.subTest(origin=origin):
                response = self.client.post(
                    "/auth/login",
                    json={"pin": "123456"},
                    headers={"Origin": origin},
                )
                self.assertEqual(response.status_code, 403)

    def test_missing_origin_blocks_authentication_mutations(self):
        endpoints = (
            "/auth/login",
            "/auth/logout",
            "/auth/forgot",
            "/auth/verify-otp",
            "/auth/reset-pin",
        )
        client_without_origin = csrf_test_client(jarvis_app.app, origin=None)
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                response = client_without_origin.post(
                    endpoint,
                    json={"pin": "123456", "otp": "123456"},
                    headers={"X-JARVIS-CSRF": "jarvis-test-csrf-token-" + ("x" * 32)},
                )
                self.assertEqual(response.status_code, 403)
                body = response.get_json()
                self.assertIn("error", body)

    def test_same_site_but_cross_origin_request_is_rejected(self):
        response = self.client.post(
            "/auth/logout",
            json={},
            headers={
                "Origin": "http://sub.localhost",
                "Sec-Fetch-Site": "same-site",
            },
        )
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
