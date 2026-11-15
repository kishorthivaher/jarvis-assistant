"""Tests for JARVIS persona modes and opt-in image analysis."""
import os
import unittest
from io import BytesIO
from unittest.mock import patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-persona-vision-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class PersonaAndVisionTests(unittest.TestCase):
    def setUp(self):
        self.client = jarvis_app.app.test_client()
        self.patches = [
            patch.object(jarvis_app, "is_server_session_valid", return_value=True),
            patch.object(jarvis_app, "get_session_id", return_value="persona-vision-owner"),
            patch.object(jarvis_app, "save_message"),
            patch.object(jarvis_app, "log_audit"),
        ]
        for item in self.patches:
            item.start()
        with self.client.session_transaction() as session:
            session["jarvis_authenticated"] = True
            session["jarvis_server_token"] = "test-session-token"

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()

    def test_persona_prompt_is_added_to_existing_ai_system_prompt(self):
        with patch.object(jarvis_app, "ask_ai_with_fallback", return_value="ok") as ask:
            brain = jarvis_app._FailoverAIBrain("owner", persona_mode="coding")
            result = brain.generate(
                [{"role": "user", "content": "Explain this Python error"}],
                system_prompt="Existing safety prompt",
            )
        self.assertEqual(result, "ok")
        prompt = ask.call_args.kwargs["system_prompt_extra"]
        self.assertIn("Existing safety prompt", prompt)
        self.assertIn("CODING MODE", prompt)

    def test_invalid_persona_falls_back_to_casual(self):
        brain = jarvis_app._FailoverAIBrain("owner", persona_mode="unknown")
        self.assertEqual(brain.persona_mode, "casual")

    def test_vision_is_disabled_by_default_without_provider_billing_opt_in(self):
        with patch.object(jarvis_app, "GEMINI_VISION_ENABLED", False):
            response = self.client.post(
                "/api/vision",
                data={"image": (BytesIO(b"not-an-image"), "photo.png")},
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("disabled", response.get_json()["error"].lower())

    def test_vision_rejects_invalid_image_signature(self):
        with (
            patch.object(jarvis_app, "GEMINI_VISION_ENABLED", True),
            patch.object(jarvis_app, "GEMINI_API_KEY", "test-key"),
            patch.object(jarvis_app.requests, "post") as provider,
        ):
            response = self.client.post(
                "/api/vision",
                data={"image": (BytesIO(b"not-an-image"), "photo.png")},
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 415)
        provider.assert_not_called()

    def test_vision_returns_429_when_daily_usage_quota_is_exhausted(self):
        png = bytes([137, 80, 78, 71, 13, 10, 26, 10]) + b"test-image"
        with (
            patch.object(jarvis_app, "GEMINI_VISION_ENABLED", True),
            patch.object(jarvis_app, "GEMINI_API_KEY", "test-key"),
            patch.object(jarvis_app, "reserve_usage_request", side_effect=jarvis_app.UsageLimitExceeded("Daily limit reached.")),
            patch.object(jarvis_app.requests, "post") as provider,
        ):
            response = self.client.post(
                "/api/vision",
                data={"image": (BytesIO(png), "photo.png")},
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 429)
        provider.assert_not_called()


if __name__ == "__main__":
    unittest.main()
