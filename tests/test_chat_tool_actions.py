"""Tests for deterministic and safe Chat-driven web search actions."""

import json
import unittest
from unittest.mock import patch

from tools.chat_actions import (
    extract_explicit_search_query,
    process_ai_tool_action,
    process_explicit_web_search,
)


def marker(payload):
    return "<JARVIS_TOOL_ACTION>" + json.dumps(payload) + "</JARVIS_TOOL_ACTION>"


class ChatToolActionTests(unittest.TestCase):
    @patch("tools.chat_actions.search_web")
    def test_explicit_search_action_returns_safe_linked_results(self, search):
        search.return_value = {
            "success": True,
            "results": [{
                "title": "Example result",
                "snippet": "A useful summary.",
                "url": "https://example.com/article",
            }],
        }
        reply = process_ai_tool_action(marker({
            "action": "web_search",
            "query": "latest AI news",
        }))
        search.assert_called_once_with("latest AI news", max_results=5)
        self.assertIn("[Example result](https://example.com/article)", reply)
        self.assertIn("A useful summary.", reply)

    @patch("tools.chat_actions.search_web")
    def test_non_action_chat_is_unchanged(self, search):
        reply = "Vanakkam Boss!"
        self.assertEqual(process_ai_tool_action(reply), reply)
        search.assert_not_called()

    @patch("tools.chat_actions.search_web")
    def test_unsupported_action_is_not_executed(self, search):
        reply = marker({"action": "delete_files"})
        self.assertEqual(process_ai_tool_action(reply), reply)
        search.assert_not_called()

    @patch("tools.chat_actions.search_web")
    def test_invalid_query_is_rejected(self, search):
        reply = process_ai_tool_action(marker({
            "action": "web_search",
            "query": " ",
        }))
        self.assertIn("valid", reply.lower())
        search.assert_not_called()

    @patch("tools.chat_actions.search_web")
    def test_failed_search_returns_safe_error(self, search):
        search.return_value = {"success": False, "results": []}
        reply = process_ai_tool_action(marker({
            "action": "web_search",
            "query": "test",
        }))
        self.assertIn("temporarily unavailable", reply)
        self.assertNotIn("JARVIS_TOOL_ACTION", reply)

    def test_extracts_search_query_from_reported_failure_prompt(self):
        prompt = (
            "Search the internet for latest AI news today "
            "and give me 5 results with links."
        )
        self.assertEqual(
            extract_explicit_search_query(prompt),
            "latest AI news today",
        )

    def test_extracts_tanglish_search_command(self):
        self.assertEqual(
            extract_explicit_search_query(
                "internet-la search pannu latest Gemini updates"
            ),
            "latest Gemini updates",
        )

    def test_ordinary_question_does_not_trigger_search(self):
        self.assertIsNone(
            extract_explicit_search_query("What is artificial intelligence?")
        )

    @patch("tools.chat_actions.search_web")
    def test_explicit_search_bypasses_ai_marker_and_returns_results(self, search):
        search.return_value = {
            "success": True,
            "results": [{
                "title": "AI industry update",
                "snippet": "A current report.",
                "url": "https://example.com/ai",
                "published": "Sun, 01 Nov 2026 08:00:00 GMT",
            }],
        }
        reply = process_explicit_web_search(
            "Search the internet for latest AI news today and give me 5 results with links."
        )
        search.assert_called_once_with("latest AI news today", max_results=5)
        self.assertIn("[AI industry update](https://example.com/ai)", reply)
        self.assertIn("Published:", reply)

    @patch("tools.chat_actions.search_web")
    def test_explicit_search_handles_provider_exception(self, search):
        search.side_effect = RuntimeError("network error")
        reply = process_explicit_web_search("search online for AI safety")
        self.assertIn("temporarily unavailable", reply)


if __name__ == "__main__":
    unittest.main()
