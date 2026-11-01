"""Origin validation tests for the PIN recovery endpoint behind Render."""

import os
import unittest
from unittest.mock import patch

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
        self.client = jarvis_app.app.test_client()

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


if __name__ == "__main__":
    unittest.main()
