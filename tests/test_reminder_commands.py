"""Tests for multilingual natural-language reminder commands and AI actions."""

import json
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-reminder-command-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app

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

    def test_tanglish_hour_with_spaced_unit(self):
        self.assert_reminder(
            "oru mani nerathula meeting start aagum nu sollu",
            "meeting start aagum", timedelta(hours=1),
        )

    def test_tamil_day(self):
        self.assert_reminder(
            "ஒரு நாள் கழித்து மருந்து நினைவூட்டு",
            "மருந்து", timedelta(days=1),
        )

    def test_missing_time_requests_clarification(self):
        self.assertEqual(
            parse_reminder_command("Remind me to drink water"),
            {"needs_time": True},
        )

    def test_ordinary_chat_is_not_treated_as_reminder(self):
        self.assertIsNone(parse_reminder_command("Tell me about reminders"))


class ReminderCommandExecutionTests(unittest.TestCase):
    def test_chat_reminder_creates_task_in_automation_manager(self):
        now = datetime(2026, 11, 1, 12, 0, tzinfo=jarvis_app.IST)
        manager = MagicMock()
        manager.create_task.return_value = {
            "task_id": "test-reminder",
            "title": "drink water",
        }
        with patch.object(jarvis_app, "AutomationManager", return_value=manager), \
             patch.object(jarvis_app, "get_db"), \
             patch.object(jarvis_app, "current_time", return_value=now), \
             patch.object(jarvis_app, "log_audit"):
            reply = jarvis_app.reminder_command(
                "innum rendu minit kalichi enaku drink water nu reminder kodu"
            )

        manager.create_task.assert_called_once_with(
            "drink water",
            (now + timedelta(minutes=2)).isoformat(),
            "none",
        )
        self.assertIn("drink water", reply)
        self.assertIn("browser push enable", reply)

    def test_missing_time_does_not_create_a_task(self):
        manager = MagicMock()
        with patch.object(jarvis_app, "AutomationManager", return_value=manager):
            reply = jarvis_app.reminder_command("Remind me to drink water")
        manager.create_task.assert_not_called()
        self.assertIn("eppo reminder venum", reply)


class AIReminderActionTests(unittest.TestCase):
    def test_valid_ai_action_creates_a_reminder(self):
        due_at = (datetime.now(jarvis_app.IST) + timedelta(minutes=15)).isoformat()
        payload = {
            "action": "create_reminder",
            "title": "Pay electricity bill",
            "due_at": due_at,
            "recurrence": "none",
        }
        manager = MagicMock()
        manager.create_task.return_value = {
            "task_id": "ai-reminder",
            "title": "Pay electricity bill",
        }
        reply = f"<JARVIS_ACTION>{json.dumps(payload)}</JARVIS_ACTION>"

        with patch.object(jarvis_app, "AutomationManager", return_value=manager), \
             patch.object(jarvis_app, "get_db"), \
             patch.object(jarvis_app, "log_audit"):
            result = jarvis_app.process_ai_reminder_action(reply)

        manager.create_task.assert_called_once_with(
            "Pay electricity bill", due_at, "none"
        )
        self.assertIn("Pay electricity bill", result)
        self.assertNotIn("JARVIS_ACTION", result)

    def test_ai_action_without_timezone_is_rejected(self):
        payload = {
            "action": "create_reminder",
            "title": "Drink water",
            "due_at": "2026-11-02T08:00:00",
            "recurrence": "none",
        }
        manager = MagicMock()
        with patch.object(jarvis_app, "AutomationManager", return_value=manager):
            result = jarvis_app.process_ai_reminder_action(
                f"<JARVIS_ACTION>{json.dumps(payload)}</JARVIS_ACTION>"
            )
        manager.create_task.assert_not_called()
        self.assertIn("valid future time", result)

    def test_ai_reply_without_action_is_unchanged(self):
        reply = "Boss, sure! I can explain that in Tamil."
        self.assertEqual(
            jarvis_app.process_ai_reminder_action(reply), reply
        )

    def test_malformed_ai_action_does_not_execute(self):
        manager = MagicMock()
        with patch.object(jarvis_app, "AutomationManager", return_value=manager):
            result = jarvis_app.process_ai_reminder_action(
                "<JARVIS_ACTION>{not valid json}</JARVIS_ACTION>"
            )
        manager.create_task.assert_not_called()
        self.assertIn("reminder details", result)


if __name__ == "__main__":
    unittest.main()
