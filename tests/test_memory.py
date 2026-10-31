
"""Tests for JARVIS memory modules."""

import unittest
from unittest.mock import MagicMock

from memory.manager import JarvisMemoryManager
from memory.search import JarvisMemorySearch
from memory.preferences import JarvisPreferences
from memory.history import JarvisConversationHistory


def make_db(conversation_column="content"):
    db = MagicMock()

    def execute(sql, params=None):
        result = MagicMock()

        # Normalize SQL so multiline queries are handled reliably.
        normalized_sql = " ".join(sql.split())

        if "PRAGMA table_info(personal_memory)" in normalized_sql:
            result.fetchall.return_value = [
                {"name": "id"},
                {"name": "session_id"},
                {"name": "memory_key"},
                {"name": "memory_value"},
                {"name": "updated_at"},
            ]

        elif "SELECT memory_key, memory_value" in normalized_sql:
            result.fetchall.return_value = [
                {
                    "memory_key": "name",
                    "memory_value": "Boss"
                },
                {
                    "memory_key": "preference:language",
                    "memory_value": "Tamil"
                },
            ]

        elif "PRAGMA table_info(conversations)" in normalized_sql:
            result.fetchall.return_value = [
                {"name": "id"},
                {"name": "session_id"},
                {"name": "role"},
                {"name": conversation_column},
                {"name": "created_at"},
            ]

        elif (
            normalized_sql.startswith("SELECT role,")
            and "FROM conversations" in normalized_sql
        ):
            # Database returns newest message first.
            result.fetchall.return_value = [
                {
                    "role": "assistant",
                    "content": "Hi Boss"
                },
                {
                    "role": "user",
                    "content": "Hello"
                },
            ]

        else:
            result.fetchall.return_value = []

        return result

    db.execute.side_effect = execute
    return db


class MemoryManagerTests(unittest.TestCase):

    def test_save_memory(self):
        manager = JarvisMemoryManager(make_db())

        self.assertTrue(
            manager.save_memory("name", "Boss")
        )

    def test_reject_empty_memory(self):
        manager = JarvisMemoryManager(make_db())

        self.assertFalse(
            manager.save_memory("", "Boss")
        )

    def test_get_memories(self):
        manager = JarvisMemoryManager(make_db())

        memories = manager.get_memories()

        self.assertEqual(memories["name"], "Boss")
        self.assertEqual(
            memories["preference:language"],
            "Tamil"
        )


class MemorySearchTests(unittest.TestCase):

    def test_search_memory(self):
        manager = MagicMock()
        manager.get_memories.return_value = {
            "name": "Boss",
            "language": "Tamil"
        }

        search = JarvisMemorySearch(manager)
        results = search.search("Tamil")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["key"], "language")


class PreferenceTests(unittest.TestCase):

    def test_save_and_get_preference(self):
        manager = MagicMock()
        manager.save_memory.return_value = True
        manager.get_memories.return_value = {
            "preference:language": "Tamil"
        }

        preferences = JarvisPreferences(manager)

        self.assertTrue(
            preferences.save_preference("language", "Tamil")
        )

        self.assertEqual(
            preferences.get_preference("language"),
            "Tamil"
        )


class ConversationHistoryTests(unittest.TestCase):

    def test_save_message(self):
        history = JarvisConversationHistory(make_db())

        self.assertTrue(
            history.save_message("session1", "user", "Hello")
        )

    def test_reject_invalid_role(self):
        history = JarvisConversationHistory(make_db())

        self.assertFalse(
            history.save_message("session1", "admin", "Hello")
        )

    def test_get_history(self):
        history = JarvisConversationHistory(make_db())

        messages = history.get_history("session1")

        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0]["content"], "Hello")
        self.assertEqual(messages[1]["content"], "Hi Boss")

    def test_get_history_with_message_column(self):
        history = JarvisConversationHistory(
            make_db(conversation_column="message")
        )

        messages = history.get_history("session1")

        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0]["content"], "Hello")
        self.assertEqual(messages[1]["content"], "Hi Boss")


    def test_save_message_rejects_blank_session_and_content(self):
        history = JarvisConversationHistory(make_db())

        self.assertFalse(history.save_message("", "user", "Hello"))
        self.assertFalse(history.save_message("session1", "user", "   "))

    def test_get_history_rejects_blank_session(self):
        db = make_db()
        history = JarvisConversationHistory(db)

        self.assertEqual(history.get_history("   "), [])
        db.execute.assert_not_called()

    def test_get_history_clamps_limit_to_safe_range(self):
        db = make_db()
        history = JarvisConversationHistory(db)

        history.get_history("session1", limit=10000)

        query_call = next(
            call for call in db.execute.call_args_list
            if "SELECT role," in " ".join(call.args[0].split())
        )
        self.assertEqual(query_call.args[1], ["session1", 100])


if __name__ == "__main__":
    unittest.main()
