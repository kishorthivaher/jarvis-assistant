"""Unit tests for news and instant web search providers."""

import unittest
from unittest.mock import Mock, patch

from tools.web_search import search_web


class WebSearchTests(unittest.TestCase):
    @patch("tools.web_search.requests.get")
    def test_news_query_parses_rss_items(self, get):
        response = Mock()
        response.raise_for_status.return_value = None
        response.content = b"""<?xml version="1.0"?>
        <rss><channel><item>
          <title>AI research update</title>
          <link>https://example.com/news</link>
          <description>A recent AI report.</description>
          <pubDate>Sun, 01 Nov 2026 08:00:00 GMT</pubDate>
        </item></channel></rss>"""
        get.return_value = response

        result = search_web("latest AI news today", max_results=5)

        self.assertTrue(result["success"])
        self.assertEqual(result["source"], "Bing News RSS")
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["title"], "AI research update")
        self.assertEqual(result["results"][0]["url"], "https://example.com/news")

    @patch("tools.web_search.requests.get")
    def test_empty_news_feed_falls_back_to_instant_answer(self, get):
        news_response = Mock()
        news_response.raise_for_status.return_value = None
        news_response.content = b"<rss><channel /></rss>"
        instant_response = Mock()
        instant_response.raise_for_status.return_value = None
        instant_response.json.return_value = {
            "AbstractText": "An AI overview.",
            "Heading": "Artificial intelligence",
            "AbstractURL": "https://example.com/ai",
            "RelatedTopics": [],
        }
        get.side_effect = [news_response, instant_response]

        result = search_web("latest AI news", max_results=5)

        self.assertTrue(result["success"])
        self.assertEqual(result["source"], "DuckDuckGo")
        self.assertEqual(result["results"][0]["url"], "https://example.com/ai")

    @patch("tools.web_search.requests.get")
    def test_network_failure_returns_safe_failure(self, get):
        import requests
        get.side_effect = requests.Timeout()

        result = search_web("latest AI news")

        self.assertFalse(result["success"])
        self.assertEqual(result["results"], [])

    def test_empty_query_is_rejected(self):
        with self.assertRaises(ValueError):
            search_web("  ")


if __name__ == "__main__":
    unittest.main()
