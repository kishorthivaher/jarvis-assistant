"""Tests for persistent browser push subscriptions and reminder delivery queue."""
import os
import sqlite3
import unittest
from unittest.mock import patch

from automation.manager import AutomationManager
from automation.push import AutomationPushManager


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
        self.connection.executescript("""
            CREATE TABLE jarvis_automation_tasks (
                task_id TEXT PRIMARY KEY, title TEXT NOT NULL, due_at INTEGER NOT NULL,
                recurrence TEXT NOT NULL DEFAULT 'none', status TEXT NOT NULL DEFAULT 'pending',
                created_at INTEGER NOT NULL, last_notified_at INTEGER
            );
            CREATE TABLE jarvis_automation_deliveries (
                delivery_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, title TEXT NOT NULL,
                due_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0, lease_until INTEGER,
                created_at INTEGER NOT NULL, sent_at INTEGER, last_error TEXT,
                UNIQUE(task_id, due_at)
            );
            CREATE TABLE jarvis_push_subscriptions (
                subscription_id TEXT PRIMARY KEY, endpoint TEXT NOT NULL,
                p256dh TEXT NOT NULL, auth TEXT NOT NULL,
                created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
            );
        """)

    def execute(self, sql, params=None):
        return Cursor(self.connection.execute(sql, params or ()))


class AutomationPushTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.push = AutomationPushManager(self.db)

    def test_saves_and_removes_valid_subscription(self):
        subscription = {
            "endpoint": "https://push.example.test/subscription/123",
            "keys": {"p256dh": "p" * 40, "auth": "a" * 20},
        }
        self.push.save_subscription(subscription)
        rows = self.db.execute(
            "SELECT endpoint FROM jarvis_push_subscriptions"
        ).fetchall()
        self.assertEqual(len(rows), 1)
        self.push.remove_subscription(subscription["endpoint"])
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) AS total FROM jarvis_push_subscriptions").fetchone()["total"],
            0,
        )

    def test_rejects_non_https_or_malformed_subscription(self):
        with self.assertRaises(ValueError):
            self.push.save_subscription({
                "endpoint": "http://not-secure.test/sub",
                "keys": {"p256dh": "p" * 40, "auth": "a" * 20},
            })
        with self.assertRaises(ValueError):
            self.push.save_subscription({
                "endpoint": "https://push.example.test/sub",
                "keys": {"p256dh": "short", "auth": "a"},
            })

    def test_dispatch_queues_due_task_without_losing_it_when_no_device_is_subscribed(self):
        self.db.execute(
            """
            INSERT INTO jarvis_automation_tasks
                (task_id, title, due_at, recurrence, status, created_at)
            VALUES ('task-1', 'Drink water', 100, 'none', 'pending', 1)
            """
        )
        with patch.dict(os.environ, {
            "VAPID_PUBLIC_KEY": "public",
            "VAPID_PRIVATE_KEY": "private",
            "VAPID_SUBJECT": "mailto:boss@example.test",
        }):
            result = self.push.dispatch_due(now=200)
        self.assertEqual(result["queued"], 1)
        self.assertEqual(result["sent"], 0)
        self.assertEqual(result["pending"], 1)
        task = self.db.execute(
            "SELECT status FROM jarvis_automation_tasks WHERE task_id = 'task-1'"
        ).fetchone()
        self.assertEqual(task["status"], "notified")
        delivery = self.db.execute(
            "SELECT status, title FROM jarvis_automation_deliveries"
        ).fetchone()
        self.assertEqual(delivery["status"], "pending")
        self.assertEqual(delivery["title"], "Drink water")

    def test_missing_vapid_configuration_does_not_claim_due_tasks(self):
        self.db.execute(
            """
            INSERT INTO jarvis_automation_tasks
                (task_id, title, due_at, recurrence, status, created_at)
            VALUES ('task-2', 'Call home', 100, 'none', 'pending', 1)
            """
        )
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                self.push.dispatch_due(now=200)
        task = self.db.execute(
            "SELECT status FROM jarvis_automation_tasks WHERE task_id = 'task-2'"
        ).fetchone()
        self.assertEqual(task["status"], "pending")


if __name__ == "__main__":
    unittest.main()
