"""Compatibility tests for legacy app memory helpers backed by JarvisMemoryManager."""

import os
import unittest
from unittest.mock import patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-memory-adapter-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class FakeMemoryDB:
    def __init__(self):
        self.saved = []
        self.rows = [
            {"memory_key": "favorite_food", "memory_value": "Dosa"},
            {"memory_key": "user_name", "memory_value": "Boss"},
        ]

    def execute(self, sql, params=None):
        normalized = " ".join(sql.split())
        if normalized.startswith("PRAGMA table_info(personal_memory)"):
            class Result:
                def fetchall(self):
                    return [
                        {"name": "id"},
                        {"name": "session_id"},
                        {"name": "memory_key"},
                        {"name": "memory_value"},
                    ]
            return Result()
        if normalized.startswith("SELECT memory_key, memory_value"):
            class Result:
                def fetchall(inner_self):
                    return self.rows
            return Result()
        self.saved.append((normalized, params))
        return None


class AppMemoryAdapterTests(unittest.TestCase):
    def test_save_memory_preserves_legacy_key_without_preference_prefix(self):
        db = FakeMemoryDB()
        with patch.object(jarvis_app, "get_db", return_value=db):
            self.assertTrue(jarvis_app.save_memory("favorite_food", "Dosa"))

        self.assertEqual(len(db.saved), 1)
        self.assertIn("favorite_food", db.saved[0][1])
        self.assertNotIn("preference:favorite_food", db.saved[0][1])

    def test_get_memories_preserves_existing_legacy_keys(self):
        db = FakeMemoryDB()
        with patch.object(jarvis_app, "get_db", return_value=db):
            memories = jarvis_app.get_memories()

        self.assertEqual(memories["favorite_food"], "Dosa")
        self.assertEqual(memories["user_name"], "Boss")
        self.assertNotIn("preference:favorite_food", memories)

    def test_memory_manager_failure_keeps_legacy_safe_return_value(self):
        with patch.object(jarvis_app, "get_db", side_effect=RuntimeError("offline")):
            self.assertFalse(jarvis_app.save_memory("favorite_food", "Dosa"))
            self.assertEqual(jarvis_app.get_memories(), {})

    def test_build_memory_context_preserves_short_memories(self):
        memories = {
            "favorite_food": "Dosa",
            "user_name": "Boss",
        }
        with patch.object(jarvis_app, "get_memories", return_value=memories):
            self.assertEqual(
                jarvis_app.build_memory_context(),
                "- favorite_food: Dosa\n- user_name: Boss",
            )

    def test_build_memory_context_is_bounded_and_marks_omitted_memories(self):
        oversized = {"long_note": "x" * (jarvis_app.MEMORY_CONTEXT_MAX_CHARS + 500)}
        with patch.object(jarvis_app, "get_memories", return_value=oversized):
            context = jarvis_app.build_memory_context()

        self.assertLessEqual(len(context), jarvis_app.MEMORY_CONTEXT_MAX_CHARS)
        self.assertTrue(context.endswith(
            "[Additional saved memories omitted to keep the prompt bounded.]"
        ))


if __name__ == "__main__":
    unittest.main()
