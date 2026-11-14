"""Tests for durable reminder and recurring-task behavior."""

import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

from automation.manager import AutomationManager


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
                last_notified_at INTEGER,
                completed_at INTEGER
            )
        """)

    def execute(self, sql, params=None):
        return Cursor(self.connection.execute(sql, params or ()))


class AutomationManagerTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.manager = AutomationManager(self.db)

    def future_iso(self, seconds=3600):
        return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()

    def test_create_and_list_one_time_reminder(self):
        task = self.manager.create_task("Call home", self.future_iso())
        self.assertEqual(task["title"], "Call home")
        self.assertEqual(task["status"], "pending")
        self.assertEqual(self.manager.list_tasks()[0]["task_id"], task["task_id"])

    def test_rejects_invalid_title_recurrence_and_past_time(self):
        with self.assertRaises(ValueError):
            self.manager.create_task(" ", self.future_iso())
        with self.assertRaises(ValueError):
            self.manager.create_task("Call home", self.future_iso(), "hourly")
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        with self.assertRaises(ValueError):
            self.manager.create_task("Call home", past)

    def test_due_one_time_reminder_is_claimed_only_once(self):
        task = self.manager.create_task("Pay bill", self.future_iso())
        due = self.manager.db.execute(
            "UPDATE jarvis_automation_tasks SET due_at = ? WHERE task_id = ? RETURNING task_id",
            (100, task["task_id"]),
        ).fetchone()
        self.assertIsNotNone(due)
        claimed = self.manager.claim_due_tasks(now=200)
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["title"], "Pay bill")
        self.assertEqual(self.manager.claim_due_tasks(now=201), [])
        self.assertEqual(self.manager.list_tasks()[0]["status"], "notified")

    def test_daily_reminder_advances_after_notification(self):
        task = self.manager.create_task("Take a break", self.future_iso(), "daily")
        self.manager.db.execute(
            "UPDATE jarvis_automation_tasks SET due_at = ? WHERE task_id = ?",
            (100, task["task_id"]),
        )
        claimed = self.manager.claim_due_tasks(now=200)
        self.assertEqual(len(claimed), 1)
        row = self.manager.list_tasks()[0]
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["due_at"], 86400 + 100)

    def test_reschedule_moves_open_reminder_and_reopens_notified_task(self):
        task = self.manager.create_task("Submit form", self.future_iso())
        self.manager.db.execute(
            "UPDATE jarvis_automation_tasks SET status = 'notified', last_notified_at = 123 WHERE task_id = ?",
            (task["task_id"],),
        )
        new_due = self.future_iso(7200)
        self.assertTrue(self.manager.reschedule_task(task["task_id"], new_due))
        row = self.manager.list_tasks()[0]
        expected = int(datetime.fromisoformat(new_due).timestamp())
        self.assertEqual(row["due_at"], expected)
        self.assertEqual(row["status"], "pending")
        self.assertIsNone(row["last_notified_at"])

    def test_reschedule_rejects_past_time_and_closed_task(self):
        task = self.manager.create_task("Pay bill", self.future_iso())
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        with self.assertRaises(ValueError):
            self.manager.reschedule_task(task["task_id"], past)
        self.manager.update_status(task["task_id"], "cancel")
        self.assertFalse(self.manager.reschedule_task(task["task_id"], self.future_iso()))

    def test_complete_and_cancel_are_terminal(self):
        first = self.manager.create_task("Finish report", self.future_iso())
        second = self.manager.create_task("Water plants", self.future_iso())
        self.assertTrue(self.manager.update_status(first["task_id"], "complete"))
        self.assertTrue(self.manager.update_status(second["task_id"], "cancel"))
        self.assertFalse(self.manager.update_status(first["task_id"], "cancel"))
        rows = {row["task_id"]: row for row in self.manager.list_tasks()}
        self.assertEqual(rows[first["task_id"]]["status"], "completed")
        self.assertIsInstance(rows[first["task_id"]]["completed_at"], int)
        self.assertIsNone(rows[second["task_id"]]["completed_at"])
        self.assertNotIn(second["task_id"], rows)


if __name__ == "__main__":
    unittest.main()
