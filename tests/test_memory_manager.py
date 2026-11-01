"""Isolated SQLite tests for JARVIS permanent memory storage."""

import sqlite3
import unittest

from memory.manager import JarvisMemoryManager


class DictRows:
    def __init__(self, cursor):
        self.cursor = cursor

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]

    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row is not None else None


class SQLiteMemoryAdapter:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=None):
        return DictRows(self.connection.execute(sql, params or []))


class MemoryManagerTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("""
            CREATE TABLE personal_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                memory_key TEXT UNIQUE,
                memory_value TEXT
            )
        """)
        self.manager = JarvisMemoryManager(
            SQLiteMemoryAdapter(self.connection)
        )

    def tearDown(self):
        self.connection.close()

    def test_saves_and_reads_memory(self):
        self.assertTrue(self.manager.save_memory("favorite_food", "Dosa"))
        self.assertEqual(
            self.manager.get_memories(),
            {"favorite_food": "Dosa"},
        )

    def test_saving_existing_key_updates_value_without_duplicate(self):
        self.assertTrue(self.manager.save_memory("favorite_food", "Dosa"))
        self.assertTrue(self.manager.save_memory("favorite_food", "Idli"))

        self.assertEqual(
            self.manager.get_memories(),
            {"favorite_food": "Idli"},
        )
        count = self.connection.execute(
            "SELECT COUNT(*) FROM personal_memory"
        ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_rejects_empty_or_non_string_values(self):
        self.assertFalse(self.manager.save_memory("", "Dosa"))
        self.assertFalse(self.manager.save_memory("favorite_food", "  "))
        self.assertFalse(self.manager.save_memory("favorite_food", None))
        self.assertFalse(self.manager.save_memory(None, "Dosa"))
        self.assertEqual(self.manager.get_memories(), {})

    def test_supports_extended_legacy_schema_columns(self):
        self.connection.execute("DROP TABLE personal_memory")
        self.connection.execute("""
            CREATE TABLE personal_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                memory_key TEXT UNIQUE,
                memory_value TEXT,
                updated_at TEXT
            )
        """)

        self.assertTrue(self.manager.save_memory("favorite_bike", "Classic 350"))
        row = self.connection.execute("""
            SELECT session_id, memory_key, memory_value, updated_at
            FROM personal_memory
        """).fetchone()

        self.assertEqual(row["session_id"], "shared")
        self.assertEqual(row["memory_key"], "favorite_bike")
        self.assertEqual(row["memory_value"], "Classic 350")
        self.assertTrue(row["updated_at"])

        self.assertTrue(self.manager.save_memory("favorite_bike", "Himalayan"))
        rows = self.connection.execute(
            "SELECT memory_value FROM personal_memory"
        ).fetchall()
        self.assertEqual([row[0] for row in rows], ["Himalayan"])


if __name__ == "__main__":
    unittest.main()
