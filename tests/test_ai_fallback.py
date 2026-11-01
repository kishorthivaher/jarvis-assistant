"""Provider failover tests; all external AI calls are mocked."""

import os
import unittest
from unittest.mock import MagicMock, patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-ai-fallback-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class AIFallbackTests(unittest.TestCase):
    def setUp(self):
        self.groq_key = patch.object(jarvis_app, "GROQ_API_KEY", "groq-test-key")
        self.gemini_key = patch.object(jarvis_app, "GEMINI_API_KEY", "gemini-test-key")
        self.reserve = patch.object(
            jarvis_app, "reserve_usage_request", return_value=700
        )
        self.release = patch.object(jarvis_app, "release_usage_reservation")
        self.groq_key.start()
        self.gemini_key.start()
        self.reserve.start()
        self.release_mock = self.release.start()

    def tearDown(self):
        for mocked in (self.release, self.reserve, self.gemini_key, self.groq_key):
            mocked.stop()

    def test_groq_success_does_not_call_gemini(self):
        with patch.object(
            jarvis_app, "ask_groq", return_value="Groq answer"
        ) as groq, patch.object(jarvis_app, "ask_gemini") as gemini:
            reply = jarvis_app.ask_ai_with_fallback("Hello", "session-1")

        self.assertEqual(reply, "Groq answer")
        groq.assert_called_once_with(
            "Hello", "session-1", system_prompt_extra=None,
            reserved_completion_tokens=700
        )
        gemini.assert_not_called()
        self.release_mock.assert_not_called()

    def test_groq_provider_failure_falls_back_to_gemini(self):
        with patch.object(
            jarvis_app, "ask_groq",
            side_effect=jarvis_app.requests.HTTPError("Groq returned 429")
        ), patch.object(
            jarvis_app, "ask_gemini", return_value="Gemini answer"
        ) as gemini:
            reply = jarvis_app.ask_ai_with_fallback("Hello", "session-1")

        self.assertEqual(reply, "Gemini answer")
        gemini.assert_called_once_with(
            "Hello", "session-1", system_prompt_extra=None,
            reserved_completion_tokens=700
        )
        self.release_mock.assert_not_called()

    def test_missing_groq_key_uses_gemini_directly(self):
        with patch.object(jarvis_app, "GROQ_API_KEY", ""), patch.object(
            jarvis_app, "ask_groq"
        ) as groq, patch.object(
            jarvis_app, "ask_gemini", return_value="Gemini answer"
        ):
            reply = jarvis_app.ask_ai_with_fallback("Hello", "session-1")

        self.assertEqual(reply, "Gemini answer")
        groq.assert_not_called()

    def test_both_provider_failures_release_shared_reservation(self):
        with patch.object(
            jarvis_app, "ask_groq",
            side_effect=jarvis_app.ProviderUnavailable("Groq unavailable")
        ), patch.object(
            jarvis_app, "ask_gemini",
            side_effect=jarvis_app.ProviderUnavailable("Gemini unavailable")
        ):
            with self.assertRaises(jarvis_app.ProviderUnavailable):
                jarvis_app.ask_ai_with_fallback("Hello", "session-1")

        self.release_mock.assert_called_once_with(700)

    def test_internal_daily_quota_limit_does_not_call_any_provider(self):
        with patch.object(
            jarvis_app, "reserve_usage_request",
            side_effect=jarvis_app.UsageLimitExceeded("Daily limit reached")
        ), patch.object(jarvis_app, "ask_groq") as groq, patch.object(
            jarvis_app, "ask_gemini"
        ) as gemini:
            with self.assertRaises(jarvis_app.UsageLimitExceeded):
                jarvis_app.ask_ai_with_fallback("Hello", "session-1")

        groq.assert_not_called()
        gemini.assert_not_called()

    def test_no_configured_provider_fails_without_reserving_quota(self):
        with patch.object(jarvis_app, "GROQ_API_KEY", ""), patch.object(
            jarvis_app, "GEMINI_API_KEY", ""
        ), patch.object(jarvis_app, "reserve_usage_request") as reserve:
            with self.assertRaises(jarvis_app.ProviderUnavailable):
                jarvis_app.ask_ai_with_fallback("Hello", "session-1")

        reserve.assert_not_called()

    def test_gemini_uses_shared_history_and_records_provider_usage(self):
        response = MagicMock()
        response.json.return_value = {
            "candidates": [{
                "content": {"parts": [{"text": "Vanakkam Boss!"}]}
            }],
            "usageMetadata": {
                "promptTokenCount": 12,
                "candidatesTokenCount": 5,
                "totalTokenCount": 17,
            },
        }
        history = [
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": "Current question"},
        ]
        with patch.object(
            jarvis_app, "get_history", return_value=history
        ), patch.object(
            jarvis_app, "build_memory_context", return_value="favorite_color: blue"
        ), patch.object(
            jarvis_app.requests, "post", return_value=response
        ) as post, patch.object(
            jarvis_app, "record_usage"
        ) as record:
            reply = jarvis_app.ask_gemini(
                "Current question", "session-1",
                reserved_completion_tokens=700
            )

        self.assertEqual(reply, "Vanakkam Boss!")
        args, kwargs = post.call_args
        self.assertEqual(
            args[0],
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-3.8-flash:generateContent"
        )
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], "gemini-test-key")
        self.assertEqual(kwargs["json"]["generationConfig"]["maxOutputTokens"], 700)
        self.assertIn("favorite_color: blue", kwargs["json"]["systemInstruction"]["parts"][0]["text"])
        self.assertEqual(
            [item["role"] for item in kwargs["json"]["contents"]],
            ["user", "model", "user"]
        )
        record.assert_called_once_with(12, 5, 17, 700)

    def test_gemini_http_error_preserves_caller_reservation(self):
        with patch.object(
            jarvis_app, "get_history", return_value=[]
        ), patch.object(
            jarvis_app, "build_memory_context", return_value=""
        ), patch.object(
            jarvis_app.requests, "post",
            side_effect=jarvis_app.requests.HTTPError("429 quota exceeded")
        ):
            with self.assertRaises(jarvis_app.requests.HTTPError):
                jarvis_app.ask_gemini("Hello", "session-1")

        self.release_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
