"""Google Gemini provider tests; all network and quota calls are isolated."""

import os
import unittest
from unittest.mock import MagicMock, patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-gemini-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class GeminiProviderTests(unittest.TestCase):
    def make_response(self):
        response = MagicMock()
        response.json.return_value = {
            "candidates": [{
                "content": {
                    "parts": [{"text": "வணக்கம் Boss"}]
                }
            }],
            "usageMetadata": {
                "promptTokenCount": 12,
                "candidatesTokenCount": 6,
                "totalTokenCount": 18,
            },
        }
        return response

    def test_gemini_request_uses_official_rest_shape_and_records_usage(self):
        response = self.make_response()
        messages = [
            {"role": "system", "content": "You are JARVIS."},
            {"role": "user", "content": "Vanakkam"},
            {"role": "assistant", "content": "Hello Boss"},
            {"role": "user", "content": "Tamil-la reply pannu"},
        ]

        with patch.object(jarvis_app, "GEMINI_API_KEY", "test-gemini-secret"), \
             patch.object(jarvis_app, "GEMINI_MODEL", "gemini-3.8-flash"), \
             patch.object(jarvis_app, "reserve_usage_request", return_value=700), \
             patch.object(jarvis_app, "record_usage") as record_usage, \
             patch.object(jarvis_app.requests, "post", return_value=response) as post:
            reply = jarvis_app.ask_gemini_messages(messages)

        self.assertEqual(reply, "வணக்கம் Boss")
        self.assertEqual(
            post.call_args.args[0],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
        )
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], "test-gemini-secret")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["systemInstruction"]["parts"][0]["text"], "You are JARVIS.")
        self.assertEqual(
            [item["role"] for item in payload["contents"]],
            ["user", "model", "user"],
        )
        self.assertEqual(payload["generationConfig"]["maxOutputTokens"], 700)
        record_usage.assert_called_once_with(12, 6, 18, 700)

    def test_gemini_is_selected_by_the_shared_chat_route(self):
        with patch.object(jarvis_app, "AI_PROVIDER", "gemini"), \
             patch.object(jarvis_app, "GEMINI_API_KEY", "test-gemini-secret"), \
             patch.object(jarvis_app, "get_history", return_value=[]), \
             patch.object(jarvis_app, "build_memory_context", return_value=""), \
             patch.object(
                 jarvis_app, "ask_gemini_messages", return_value="Gemini reply"
             ) as gemini_call:
            reply = jarvis_app.ask_groq("Hello Boss", "test-session")

        self.assertEqual(reply, "Gemini reply")
        gemini_call.assert_called_once()
        sent_messages = gemini_call.call_args.args[0]
        self.assertEqual(sent_messages[-1], {"role": "user", "content": "Hello Boss"})
        self.assertEqual(sent_messages[0]["role"], "system")

    def test_missing_gemini_key_fails_before_reserving_or_sending(self):
        with patch.object(jarvis_app, "GEMINI_API_KEY", ""), \
             patch.object(jarvis_app, "reserve_usage_request") as reserve, \
             patch.object(jarvis_app.requests, "post") as post:
            with self.assertRaisesRegex(RuntimeError, "GEMINI_API_KEY is missing"):
                jarvis_app.ask_gemini_messages([
                    {"role": "user", "content": "Hello"}
                ])

        reserve.assert_not_called()
        post.assert_not_called()

    def test_network_failure_releases_reserved_completion_tokens(self):
        with patch.object(jarvis_app, "GEMINI_API_KEY", "test-gemini-secret"), \
             patch.object(jarvis_app, "reserve_usage_request", return_value=700), \
             patch.object(jarvis_app, "release_usage_reservation") as release, \
             patch.object(
                 jarvis_app.requests, "post",
                 side_effect=jarvis_app.requests.Timeout("network timeout")
             ):
            with self.assertRaises(jarvis_app.requests.Timeout):
                jarvis_app.ask_gemini_messages([
                    {"role": "user", "content": "Hello"}
                ])

        release.assert_called_once_with(700)

    def test_missing_usage_metadata_fails_closed(self):
        response = MagicMock()
        response.json.return_value = {
            "candidates": [{
                "content": {"parts": [{"text": "A response"}]}
            }]
        }
        with patch.object(jarvis_app, "GEMINI_API_KEY", "test-gemini-secret"), \
             patch.object(jarvis_app, "reserve_usage_request", return_value=700), \
             patch.object(jarvis_app, "lock_daily_token_quota") as lock_quota, \
             patch.object(jarvis_app.requests, "post", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "usage metadata was invalid"):
                jarvis_app.ask_gemini_messages([
                    {"role": "user", "content": "Hello"}
                ])

        lock_quota.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
