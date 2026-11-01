"""Tests for safe AI-driven reminder management."""

import json
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from automation.manager import AutomationManager
from automation.chat_actions import process_ai_automation_action


class Cursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]


class Database:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("""
            CREATE TABLE jarvis_automation_tasks (
                task_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                due_at INTEGER NOT NULL,
                recurrence TEXT NOT NULL DEFAULT 'none',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at INTEGER NOT NULL,
                last_notified_at INTEGER
            )
        """)

    def execute(self, sql, params=None):
        return Cursor(self.connection.execute(sql, params or ()))


def marker(action):
    return "<JARVIS_ACTION>" + json.dumps(action) + "</JARVIS_ACTION>"


class ChatAutomationActionTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.manager = AutomationManager(self.db)

    def future(self, hours=2):
        return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()

    def run_action(self, action):
        return process_ai_automation_action(
            marker(action), self.db, ZoneInfo("Asia/Kolkata")
        )

    def test_list_only_shows_open_reminders(self):
        self.manager.create_task("Pay bill", self.future())
        closed = self.manager.create_task("Old task", self.future())
        self.manager.update_status(closed["task_id"], "complete")
        reply = self.run_action({"action": "list_reminders"})
        self.assertIn("Pay bill", reply)
        self.assertNotIn("Old task", reply)

    def test_cancel_requires_exact_unique_title(self):
        task = self.manager.create_task("Pay electricity bill", self.future())
        reply = self.run_action({
            "action": "cancel_reminder",
            "title": "Pay electricity bill",
        })
        self.assertIn("cancel", reply.lower())
        status = self.db.execute(
            "SELECT status FROM jarvis_automation_tasks WHERE task_id = ?",
            (task["task_id"],),
        ).fetchone()["status"]
        self.assertEqual(status, "cancelled")

    def test_ambiguous_duplicate_titles_are_not_changed(self):
        self.manager.create_task("Call home", self.future())
        self.manager.create_task("Call home", self.future(3))
        reply = self.run_action({
            "action": "cancel_reminder",
            "title": "Call home",
        })
        self.assertIn("multiple", reply)
        self.assertTrue(all(
            row["status"] == "pending"
            for row in self.manager.list_tasks()
        ))

    def test_reschedule_uses_manager_future_time_validation(self):
        task = self.manager.create_task("Submit form", self.future())
        new_due = self.future(5)
        reply = self.run_action({
            "action": "reschedule_reminder",
            "title": "Submit form",
            "due_at": new_due,
        })
        self.assertIn("reschedule", reply.lower())
        updated = next(
            row for row in self.manager.list_tasks()
            if row["task_id"] == task["task_id"]
        )
        self.assertEqual(
            updated["due_at"],
            int(datetime.fromisoformat(new_due).timestamp()),
        )

    def test_past_reschedule_is_rejected_without_mutation(self):
        task = self.manager.create_task("Submit form", self.future())
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        reply = self.run_action({
            "action": "reschedule_reminder",
            "title": "Submit form",
            "due_at": past,
        })
        self.assertIn("future", reply.lower())
        self.assertEqual(
            self.manager.list_tasks()[0]["task_id"], task["task_id"]
        )
        self.assertEqual(self.manager.list_tasks()[0]["status"], "pending")

    def test_non_action_reply_is_unchanged(self):
        reply = "Hello Boss, how can I help?"
        self.assertEqual(
            process_ai_automation_action(reply, self.db), reply
        )


if __name__ == "__main__":
    unittest.main()
