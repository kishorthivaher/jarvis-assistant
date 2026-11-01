
"""JARVIS permanent memory manager."""

from datetime import datetime
from zoneinfo import ZoneInfo


class JarvisMemoryManager:
    """Manage JARVIS memories using the existing Turso database."""

    def __init__(self, db):
        self.db = db

    def get_columns(self):
        rows = self.db.execute(
            "PRAGMA table_info(personal_memory)"
        ).fetchall()

        return {row["name"] for row in rows}

    def save_memory(self, key, value):
        if not isinstance(key, str) or not key.strip():
            return False

        if not isinstance(value, str) or not value.strip():
            return False

        try:
            columns = self.get_columns()

            if not {"memory_key", "memory_value"}.issubset(columns):
                raise RuntimeError("Unexpected personal_memory schema")

            names = []
            values = []

            if "session_id" in columns:
                names.append("session_id")
                values.append("shared")

            names.extend(["memory_key", "memory_value"])
            values.extend([key.strip(), value.strip()])

            if "updated_at" in columns:
                names.append("updated_at")
                values.append(
                    datetime.now(ZoneInfo("Asia/Kolkata")).isoformat()
                )

            column_sql = ", ".join(names)
            placeholders = ", ".join(["?"] * len(values))

            updates = ["memory_value = excluded.memory_value"]

            if "session_id" in columns:
                updates.append("session_id = excluded.session_id")

            if "updated_at" in columns:
                updates.append("updated_at = excluded.updated_at")

            update_sql = ", ".join(updates)

            self.db.execute(
                f"""
                INSERT INTO personal_memory ({column_sql})
                VALUES ({placeholders})
                ON CONFLICT DO UPDATE SET {update_sql}
                """,
                values
            )

            return True

        except Exception as error:
            print("JARVIS memory save error:", type(error).__name__)
            return False

    def get_memories(self):
        try:
            columns = self.get_columns()

            if not {"memory_key", "memory_value"}.issubset(columns):
                raise RuntimeError("Unexpected personal_memory schema")

            rows = self.db.execute("""
                SELECT memory_key, memory_value
                FROM personal_memory
                ORDER BY rowid ASC
            """).fetchall()

            memories = {}

            for row in rows:
                if row.get("memory_key"):
                    memories[row["memory_key"]] = row.get("memory_value")

            return memories

        except Exception as error:
            print("JARVIS memory retrieval error:", type(error).__name__)
            return {}
