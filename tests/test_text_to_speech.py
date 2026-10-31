
"""Tests for JARVIS text-to-speech foundation."""

import unittest

from voice.text_to_speech import JarvisTextToSpeech


class TextToSpeechTests(unittest.TestCase):

    def test_default_language(self):
        service = JarvisTextToSpeech()

        self.assertEqual(service.language, "ta-IN")

    def test_custom_language(self):
        service = JarvisTextToSpeech(language="en-IN")

        self.assertEqual(service.language, "en-IN")

    def test_status_not_ready(self):
        service = JarvisTextToSpeech()

        status = service.get_status()

        self.assertFalse(status["ready"])

    def test_status_contains_language(self):
        service = JarvisTextToSpeech(language="ta-IN")

        status = service.get_status()

        self.assertEqual(status["language"], "ta-IN")

    def test_status_message(self):
        service = JarvisTextToSpeech()

        status = service.get_status()

        self.assertEqual(
            status["message"],
            "Speech synthesis provider is not connected."
        )


if __name__ == "__main__":
    unittest.main()
