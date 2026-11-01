"""Tests for safe Chat-driven web search actions."""

import unittest
from unittest.mock import patch

from tools.chat_actions import process_ai_tool_action


def marker(payload):
    import json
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


if __name__ == "__main__":
    unittest.main()
