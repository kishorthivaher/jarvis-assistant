
"""Tests for JARVIS speech-to-text foundation."""

import unittest

from voice.speech_to_text import JarvisSpeechToText


class SpeechToTextTests(unittest.TestCase):

    def test_default_language(self):
        service = JarvisSpeechToText()

        self.assertEqual(service.language, "ta-IN")

    def test_custom_language(self):
        service = JarvisSpeechToText(language="en-IN")

        self.assertEqual(service.language, "en-IN")

    def test_status_not_ready(self):
        service = JarvisSpeechToText()

        status = service.get_status()

        self.assertFalse(status["ready"])

    def test_status_contains_language(self):
        service = JarvisSpeechToText(language="ta-IN")

        status = service.get_status()

        self.assertEqual(status["language"], "ta-IN")

    def test_status_message(self):
        service = JarvisSpeechToText()

        status = service.get_status()

        self.assertEqual(
            status["message"],
            "Speech recognition provider is not connected."
        )


if __name__ == "__main__":
    unittest.main()
