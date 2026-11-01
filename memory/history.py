
"""JARVIS conversation history manager."""

from datetime import datetime, timezone


class JarvisConversationHistory:
    """Save and retrieve conversation messages."""

    def __init__(self, db):
        self.db = db

    def _get_columns(self):
        rows = self.db.execute(
            "PRAGMA table_info(conversations)"
        ).fetchall()

        return {row["name"] for row in rows}

    def _content_column(self):
        columns = self._get_columns()

        if "content" in columns:
            return "content"

        if "message" in columns:
            return "message"

        raise RuntimeError(
            "Conversation content column not found."
        )

    def save_message(self, session_id, role, content):
        if not all(
            isinstance(value, str) and value.strip()
            for value in (session_id, role, content)
        ):
            return False

        if role not in {"user", "assistant"}:
            return False

        try:
            columns = self._get_columns()

            if not {"session_id", "role"}.issubset(columns):
                raise RuntimeError(
                    "Unexpected conversations schema."
                )

            content_column = self._content_column()

            names = [
                "session_id",
                "role",
                content_column
            ]

            values = [
                session_id.strip(),
                role,
                content
            ]

            if "created_at" in columns:
                names.append("created_at")
                values.append(
                    datetime.now(timezone.utc).isoformat()
                )

            column_sql = ", ".join(names)
            placeholders = ", ".join(
                ["?"] * len(values)
            )

            self.db.execute(
                f"""
                INSERT INTO conversations ({column_sql})
                VALUES ({placeholders})
                """,
                values
            )

            return True

        except Exception as error:
            print(
                "JARVIS history save error:",
                type(error).__name__
            )
            return False

    def get_history(self, session_id, limit=20):
        if (
            not isinstance(session_id, str)
            or not session_id.strip()
        ):
            return []

        try:
            limit = max(1, min(int(limit), 100))
            content_column = self._content_column()

            rows = self.db.execute(
                f"""
                SELECT
                    role,
                    {content_column} AS content
                FROM conversations
                WHERE session_id = ?
                ORDER BY rowid DESC
                LIMIT ?
                """,
                [session_id.strip(), limit]
            ).fetchall()

            return list(reversed(rows))

        except Exception as error:
            print(
                "JARVIS history retrieval error:",
                type(error).__name__
            )
            return []
