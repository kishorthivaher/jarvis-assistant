"""Persistent reminder and recurring-task management for JARVIS."""

from datetime import datetime, timezone
import uuid


class AutomationManager:
    """Store owner reminders in the configured durable database."""

    def __init__(self, db):
        self.db = db

    @staticmethod
    def _parse_due_at(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("A reminder date and time are required.")
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("Use a valid date and time.") from error
        if parsed.tzinfo is None:
            raise ValueError("Date and time must include a timezone.")
        timestamp = int(parsed.astimezone(timezone.utc).timestamp())
        now = int(datetime.now(timezone.utc).timestamp())
        if timestamp <= now:
            raise ValueError("Choose a future date and time.")
        if timestamp > now + 366 * 24 * 60 * 60:
            raise ValueError("Reminders can be scheduled up to one year ahead.")
        return timestamp

    def create_task(self, title, due_at, recurrence="none"):
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Reminder title is required.")
        title = title.strip()
        if len(title) > 160:
            raise ValueError("Reminder title must be 160 characters or fewer.")
        if recurrence not in {"none", "daily", "weekly"}:
            raise ValueError("Choose once, daily, or weekly recurrence.")
        due_timestamp = self._parse_due_at(due_at)
        task_id = uuid.uuid4().hex
        created_at = int(datetime.now(timezone.utc).timestamp())
        self.db.execute(
            """
            INSERT INTO jarvis_automation_tasks
                (task_id, title, due_at, recurrence, status,
                 created_at, last_notified_at)
            VALUES (?, ?, ?, ?, 'pending', ?, NULL)
            """,
            (task_id, title, due_timestamp, recurrence, created_at),
        )
        return {
            "task_id": task_id,
            "title": title,
            "due_at": due_timestamp,
            "recurrence": recurrence,
            "status": "pending",
            "completed_at": None,
        }

    def list_tasks(self, limit=100):
        rows = self.db.execute(
            """
            SELECT task_id, title, due_at, recurrence, status,
                   created_at, last_notified_at, completed_at
            FROM jarvis_automation_tasks
            WHERE status != 'cancelled'
            ORDER BY
                CASE WHEN status IN ('pending', 'notified') THEN 0 ELSE 1 END,
                due_at ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return rows

    def update_status(self, task_id, action):
        if not isinstance(task_id, str) or not task_id or len(task_id) > 64:
            raise ValueError("Invalid task identifier.")
        if action not in {"complete", "cancel"}:
            raise ValueError("Unsupported task action.")
        status = "completed" if action == "complete" else "cancelled"
        completed_at = (
            int(datetime.now(timezone.utc).timestamp())
            if action == "complete" else None
        )
        row = self.db.execute(
            """
            UPDATE jarvis_automation_tasks
            SET status = ?, completed_at = ?
            WHERE task_id = ?
              AND status IN ('pending', 'notified')
            RETURNING task_id
            """,
            (status, completed_at, task_id),
        ).fetchone()
        return row is not None

    def reschedule_task(self, task_id, due_at):
        """Move an open reminder to a new future date/time."""
        if not isinstance(task_id, str) or not task_id or len(task_id) > 64:
            raise ValueError("Invalid task identifier.")
        due_timestamp = self._parse_due_at(due_at)
        row = self.db.execute(
            """
            UPDATE jarvis_automation_tasks
            SET due_at = ?, status = 'pending', last_notified_at = NULL
            WHERE task_id = ? AND status IN ('pending', 'notified')
            RETURNING task_id
            """,
            (due_timestamp, task_id),
        ).fetchone()
        return row is not None

    def claim_due_tasks(self, now=None, enqueue_push=False):
        """Claim due tasks once; recurring tasks advance to their next date.

        This is intentionally invoked by an authenticated active client. On
        Render's free web plan, an in-process background loop cannot promise
        delivery while the service is asleep.
        """
        now = int(now or datetime.now(timezone.utc).timestamp())
        rows = self.db.execute(
            """
            SELECT task_id, title, due_at, recurrence
            FROM jarvis_automation_tasks
            WHERE status = 'pending' AND due_at <= ?
            ORDER BY due_at ASC
            LIMIT 50
            """,
            (now,),
        ).fetchall()

        claimed = []
        for row in rows:
            recurrence = row["recurrence"]
            if enqueue_push:
                import hashlib
                delivery_id = hashlib.sha256(
                    f'{row["task_id"]}:{int(row["due_at"])}'.encode("utf-8")
                ).hexdigest()
                self.db.execute(
                    """
                    INSERT OR IGNORE INTO jarvis_automation_deliveries
                        (delivery_id, task_id, title, due_at, status,
                         attempts, lease_until, created_at, sent_at, last_error)
                    VALUES (?, ?, ?, ?, 'pending', 0, NULL, ?, NULL, NULL)
                    """,
                    (
                        delivery_id, row["task_id"], row["title"],
                        int(row["due_at"]), now,
                    ),
                )
            if recurrence in {"daily", "weekly"}:
                interval = 86400 if recurrence == "daily" else 604800
                next_due = int(row["due_at"]) + interval
                while next_due <= now:
                    next_due += interval
                updated = self.db.execute(
                    """
                    UPDATE jarvis_automation_tasks
                    SET due_at = ?, last_notified_at = ?
                    WHERE task_id = ? AND status = 'pending' AND due_at <= ?
                    RETURNING task_id
                    """,
                    (next_due, now, row["task_id"], now),
                ).fetchone()
            else:
                updated = self.db.execute(
                    """
                    UPDATE jarvis_automation_tasks
                    SET status = 'notified', last_notified_at = ?
                    WHERE task_id = ? AND status = 'pending' AND due_at <= ?
                    RETURNING task_id
                    """,
                    (now, row["task_id"], now),
                ).fetchone()
            if updated:
                claimed.append({
                    "task_id": row["task_id"],
                    "title": row["title"],
                    "due_at": int(row["due_at"]),
                    "recurrence": recurrence,
                })
        return claimed
