"""Focused tests for JARVIS preference extraction and legacy migration."""

import os
import unittest
from unittest.mock import patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-memory-preference-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class PreferenceExtractionTests(unittest.TestCase):
    def test_extracts_favourite_food(self):
        self.assertEqual(
            jarvis_app.extract_preference("My favourite food is Dosa."),
            ("favorite_food", "Dosa"),
        )

    def test_extracts_favorite_bike_without_is(self):
        self.assertEqual(
            jarvis_app.extract_preference("my favorite bike Royal Enfield"),
            ("favorite_bike", "Royal Enfield"),
        )

    def test_accepts_supported_spelling_variants(self):
        self.assertEqual(
            jarvis_app.extract_preference("my fav colour is blue"),
            ("favorite_colour", "blue"),
        )
        self.assertEqual(
            jarvis_app.extract_preference("my favourtie game is chess"),
            ("favorite_game", "chess"),
        )

    def test_extracts_user_name(self):
        self.assertEqual(
            jarvis_app.extract_preference("My name is Kishor."),
            ("user_name", "Kishor"),
        )

    def test_ignores_unsupported_or_empty_preferences(self):
        self.assertIsNone(
            jarvis_app.extract_preference("my favourite planet is Mars")
        )
        self.assertIsNone(
            jarvis_app.extract_preference("my favourite food is")
        )
        self.assertIsNone(jarvis_app.extract_preference("hello JARVIS"))

    def test_preference_question_recognizes_supported_categories(self):
        self.assertEqual(
            jarvis_app.preference_question("What's my favourite food?"),
            "favorite_food",
        )
        self.assertEqual(
            jarvis_app.preference_question("Tell me my fav bike"),
            "favorite_bike",
        )
        self.assertIsNone(
            jarvis_app.preference_question("What is my favourite planet?")
        )

    def test_legacy_migration_only_saves_extractable_prefixed_entries(self):
        legacy = {
            "pref_1": "my favourite food is Dosa",
            "memory_2": "my name is Kishor",
            "unrelated": "my favourite bike is Royal Enfield",
            "pref_3": "",
        }
        with patch.object(jarvis_app, "get_memories", return_value=legacy), \
             patch.object(jarvis_app, "save_memory", return_value=True) as save:
            jarvis_app.migrate_legacy_memories()

        self.assertEqual(
            [call.args for call in save.call_args_list],
            [
                ("favorite_food", "Dosa"),
                ("user_name", "Kishor"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
