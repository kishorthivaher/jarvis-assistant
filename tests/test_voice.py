
"""Tests for JARVIS voice and language modules."""

import unittest

from voice.language import detect_script


class LanguageDetectionTests(unittest.TestCase):

    def test_detect_tamil(self):
        self.assertEqual(
            detect_script("வணக்கம்"),
            "tamil"
        )

    def test_detect_english(self):
        self.assertEqual(
            detect_script("Hello Boss"),
            "latin"
        )

    def test_detect_mixed_tamil_english(self):
        self.assertEqual(
            detect_script("வணக்கம் Boss"),
            "mixed"
        )

    def test_detect_tanglish(self):
        self.assertEqual(
            detect_script("Vanakkam Boss"),
            "latin"
        )

    def test_empty_text(self):
        self.assertEqual(
            detect_script(""),
            "unknown"
        )

    def test_whitespace(self):
        self.assertEqual(
            detect_script("   "),
            "unknown"
        )

    def test_non_string_input(self):
        self.assertEqual(
            detect_script(None),
            "unknown"
        )

    def test_numbers_only(self):
        self.assertEqual(
            detect_script("12345"),
            "unknown"
        )

    def test_symbols_only(self):
        self.assertEqual(
            detect_script("@#$%"),
            "unknown"
        )


if __name__ == "__main__":
    unittest.main()
