
"""Tests for JARVIS wake-word foundation."""

import unittest

from voice.wake_word import JarvisWakeWord


class WakeWordTests(unittest.TestCase):

    def test_default_keyword(self):
        service = JarvisWakeWord()

        self.assertEqual(service.keyword, "Hey JARVIS")

    def test_custom_keyword(self):
        service = JarvisWakeWord(keyword="Hello JARVIS")

        self.assertEqual(service.keyword, "Hello JARVIS")

    def test_status_not_ready(self):
        service = JarvisWakeWord()

        status = service.get_status()

        self.assertFalse(status["ready"])

    def test_status_contains_keyword(self):
        service = JarvisWakeWord()

        status = service.get_status()

        self.assertEqual(status["keyword"], "Hey JARVIS")

    def test_status_message(self):
        service = JarvisWakeWord()

        status = service.get_status()

        self.assertEqual(
            status["message"],
            "Wake-word detection provider is not connected."
        )


if __name__ == "__main__":
    unittest.main()
