"""Regression tests for explicit preference extraction and lookup."""

import unittest

from memory.preference_parser import (
    extract_favorite_preference,
    favorite_question_key,
)


class FavoritePreferenceParserTests(unittest.TestCase):
    def test_extracts_english_color_with_is(self):
        self.assertEqual(
            extract_favorite_preference("my favourite color is red"),
            ("favorite_colour", "red"),
        )

    def test_extracts_bike_without_is(self):
        self.assertEqual(
            extract_favorite_preference("My favourite bike mt"),
            ("favorite_bike", "mt"),
        )

    def test_extracts_common_tanglish_statement_and_typo(self):
        self.assertEqual(
            extract_favorite_preference("ennoda favrate color red"),
            ("favorite_colour", "red"),
        )

    def test_extracts_multword_value(self):
        self.assertEqual(
            extract_favorite_preference("my favorite bike is MT 15"),
            ("favorite_bike", "MT 15"),
        )

    def test_does_not_save_incomplete_preference(self):
        self.assertIsNone(
            extract_favorite_preference("my favourite bike is")
        )
        self.assertIsNone(
            extract_favorite_preference("my favourite color")
        )

    def test_question_lookup_handles_english_variants(self):
        for question in (
            "What my favourite color",
            "What's my favorite colour?",
            "What is my favourite bike?",
        ):
            with self.subTest(question=question):
                self.assertIsNotNone(favorite_question_key(question))

        self.assertEqual(
            favorite_question_key("What my favourite color"),
            "favorite_colour",
        )
        self.assertEqual(
            favorite_question_key("What is my favourite bike?"),
            "favorite_bike",
        )

    def test_question_lookup_handles_tanglish_and_typo(self):
        self.assertEqual(
            favorite_question_key("ennoda favrate color ethu"),
            "favorite_colour",
        )

    def test_unrelated_message_is_not_a_preference_question(self):
        self.assertIsNone(favorite_question_key("Hello JARVIS"))


if __name__ == "__main__":
    unittest.main()
