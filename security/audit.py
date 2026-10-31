
"""JARVIS security audit logging."""

import json
from datetime import datetime, timezone


def ensure_audit_table(cursor):
    """Create the audit table without modifying existing data."""
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            target TEXT,
            status TEXT NOT NULL,
            details TEXT,
            created_at TEXT NOT NULL
        )
    """)


def record_action(cursor, action, target=None,
                  status="success", details=None):
    """Record an action using the application's database cursor."""

    if not action or not isinstance(action, str):
        raise ValueError("A valid action is required.")

    if status not in {"success", "failed", "blocked"}:
        raise ValueError("Invalid audit status.")

    ensure_audit_table(cursor)

    safe_details = json.dumps(
        details if isinstance(details, dict) else {},
        ensure_ascii=False
    )

    created_at = datetime.now(timezone.utc).isoformat()

    cursor.execute("""
        INSERT INTO jarvis_audit_log
        (action, target, status, details, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (
        action,
        target,
        status,
        safe_details,
        created_at
    ))


class JarvisAudit:
    """JARVIS audit logger."""

    @staticmethod
    def record(cursor, action, target=None,
               status="success", details=None):
        record_action(
            cursor,
            action,
            target,
            status,
            details
        )
