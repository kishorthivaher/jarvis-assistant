"""JARVIS conversation history manager."""

from datetime import datetime, timezone


class JarvisConversationHistory:
    """Save and retrieve conversation messages."""

    def __init__(self, db):
        self.db = db

    def save_message(self, session_id, role, content):
        if not all(isinstance(x, str) and x.strip()
                   for x in (session_id, role, content)):
            return False

        if role not in {"user", "assistant"}:
            return False

        try:
            columns = {
                row["name"]
                for row in self.db.execute(
                    "PRAGMA table_info(conversations)"
                ).fetchall()
            }

            required = {"session_id", "role", "content"}

            if not required.issubset(columns):
                raise RuntimeError("Unexpected conversations schema")

            names = ["session_id", "role", "content"]
            values = [session_id, role, content]

            if "created_at" in columns:
                names.append("created_at")
                values.append(datetime.now(timezone.utc).isoformat())

            column_sql = ", ".join(names)
            placeholders = ", ".join(["?"] * len(values))

            self.db.execute(
                f"""
                INSERT INTO conversations ({column_sql})
                VALUES ({placeholders})
                """,
                values
            )

            return True

        except Exception as error:
            print("JARVIS history save error:", type(error).__name__)
            return False

    def get_history(self, session_id, limit=20):
        if not isinstance(session_id, str) or not session_id.strip():
            return []

        try:
            limit = max(1, min(int(limit), 100))

            rows = self.db.execute(
                """
                SELECT role, content
                FROM conversations
                WHERE session_id = ?
                ORDER BY rowid DESC
                LIMIT ?
                """,
                [session_id, limit]
            ).fetchall()

            return list(reversed(rows))

        except Exception as error:
            print("JARVIS history retrieval error:", type(error).__name__)
            return []
