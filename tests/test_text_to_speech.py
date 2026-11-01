"""Tests for server-side JARVIS neural speech synthesis."""

import unittest
from unittest.mock import patch

from voice.text_to_speech import JarvisTextToSpeech, MAX_SPEECH_CHARACTERS


class TextToSpeechTests(unittest.TestCase):
    def setUp(self):
        self.service = JarvisTextToSpeech()

    def test_tamil_uses_fixed_male_tamil_voice(self):
        self.assertEqual(
            self.service.select_voice("வணக்கம் Boss"),
            "ta-IN-ValluvarNeural",
        )

    def test_tanglish_and_english_use_fixed_male_english_voice(self):
        self.assertEqual(
            self.service.select_voice("Vanakkam Boss"),
            "en-IN-PrabhatNeural",
        )
        self.assertEqual(
            self.service.select_voice("Hello Boss"),
            "en-IN-PrabhatNeural",
        )

    def test_mixed_tamil_and_english_uses_tamil_male_voice(self):
        self.assertEqual(
            self.service.select_voice("வணக்கம் Boss"),
            "ta-IN-ValluvarNeural",
        )

    def test_forced_language_selects_fixed_voice(self):
        self.assertEqual(
            JarvisTextToSpeech(language="en-IN").select_voice("வணக்கம்"),
            "en-IN-PrabhatNeural",
        )
        self.assertEqual(
            JarvisTextToSpeech(language="ta-IN").select_voice("Hello"),
            "ta-IN-ValluvarNeural",
        )

    def test_synthesize_rejects_empty_text(self):
        with self.assertRaises(ValueError):
            self.service.synthesize("  ")

    def test_synthesize_rejects_oversized_text(self):
        with self.assertRaises(ValueError):
            self.service.synthesize("a" * (MAX_SPEECH_CHARACTERS + 1))

    def test_synthesize_uses_selected_voice(self):
        with patch.object(
            self.service, "synthesize_with_voice", return_value=b"mp3"
        ) as synthesize:
            self.assertEqual(self.service.synthesize("வணக்கம்"), b"mp3")
            synthesize.assert_called_once_with(
                "வணக்கம்", "ta-IN-ValluvarNeural"
            )

    def test_status_reports_neural_voice_readiness(self):
        status = self.service.get_status()
        self.assertTrue(status["ready"])
        self.assertEqual(status["voices"]["tamil"], "ta-IN-ValluvarNeural")
        self.assertEqual(status["voices"]["english"], "en-IN-PrabhatNeural")


if __name__ == "__main__":
    unittest.main()
