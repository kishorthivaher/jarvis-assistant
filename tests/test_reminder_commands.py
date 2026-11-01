"""Tests for deterministic natural-language reminder commands."""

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
    def test_tanglish_rendu_minit_kalichi_extracts_drink_water(self):
        parsed = parse_reminder_command(
            "JARVIS, innum rendu minit kalichi enaku drink water nu reminder kodu"
        )
        self.assertEqual(parsed["title"], "drink water")
        self.assertEqual(parsed["delay"], timedelta(minutes=2))

    def test_tanglish_minutes_la_notification_command_is_parsed(self):
        parsed = parse_reminder_command(
            "JARVIS, 2 minutes la test notification kudu"
        )
        self.assertEqual(parsed["title"], "notification")
        self.assertEqual(parsed["delay"], timedelta(minutes=2))

    def test_english_relative_reminder_is_parsed(self):
        parsed = parse_reminder_command(
            "Remind me to drink water in 2 minutes"
        )
        self.assertEqual(parsed["title"], "drink water")
        self.assertEqual(parsed["delay"], timedelta(minutes=2))

    def test_tamil_script_relative_reminder_is_parsed(self):
        parsed = parse_reminder_command(
            "இன்னும் 2 நிமிடத்தில் தண்ணீர் குடிக்க நினைவூட்டு"
        )
        self.assertEqual(parsed["title"], "தண்ணீர் குடிக்க")
        self.assertEqual(parsed["delay"], timedelta(minutes=2))

    def test_reminder_without_time_requests_clarification(self):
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
        self.assertIn("dashboard open", reply)

    def test_missing_time_does_not_create_a_task(self):
        manager = MagicMock()
        with patch.object(jarvis_app, "AutomationManager", return_value=manager):
            reply = jarvis_app.reminder_command("Remind me to drink water")
        manager.create_task.assert_not_called()
        self.assertIn("eppo reminder venum", reply)


if __name__ == "__main__":
    unittest.main()
