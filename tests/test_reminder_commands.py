"""Tests for multilingual natural-language reminder commands."""

import unittest
from datetime import timedelta

from automation.commands import parse_reminder_command


class ReminderCommandParserTests(unittest.TestCase):
    def assert_reminder(self, message, expected_title, expected_delay):
        parsed = parse_reminder_command(message)
        self.assertEqual(parsed["title"], expected_title)
        self.assertEqual(parsed["delay"], expected_delay)

    def test_english_relative_reminder(self):
        self.assert_reminder(
            "Remind me to drink water in 2 minutes",
            "drink water", timedelta(minutes=2),
        )

    def test_tanglish_existing_phrase(self):
        self.assert_reminder(
            "JARVIS, innum rendu minit kalichi enaku drink water nu reminder kodu",
            "drink water", timedelta(minutes=2),
        )

    def test_tanglish_minutes_la_notification(self):
        self.assert_reminder(
            "JARVIS, 2 minutes la test notification kudu",
            "test", timedelta(minutes=2),
        )

    def test_tanglish_nimishathula(self):
        self.assert_reminder(
            "rendu nimishathula water kudikka nyabagam paduthu",
            "water kudikka", timedelta(minutes=2),
        )

    def test_tamil_script_number_and_unit(self):
        self.assert_reminder(
            "இன்னும் ரெண்டு நிமிஷத்துல தண்ணீர் குடிக்க ஞாபகப்படுத்து",
            "தண்ணீர் குடிக்க", timedelta(minutes=2),
        )

    def test_tamil_script_standard_words(self):
        self.assert_reminder(
            "இரண்டு நிமிடத்தில் தண்ணீர் குடிக்க நினைவூட்டு",
            "தண்ணீர் குடிக்க", timedelta(minutes=2),
        )

    def test_tanglish_hour(self):
        self.assert_reminder(
            "oru mani nerathula meeting start aagum nu sollu",
            "meeting start aagum", timedelta(hours=1),
        )

    def test_tamil_day(self):
        self.assert_reminder(
            "நாளை" if False else "ஒரு நாள் கழித்து மருந்து நினைவூட்டு",
            "மருந்து", timedelta(days=1),
        )

    def test_missing_time_requests_clarification(self):
        self.assertEqual(
            parse_reminder_command("Remind me to drink water"),
            {"needs_time": True},
        )

    def test_ordinary_chat_is_not_treated_as_reminder(self):
        self.assertIsNone(parse_reminder_command("Tell me about reminders"))


if __name__ == "__main__":
    unittest.main()
