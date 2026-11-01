"""Turso-compatible JARVIS security audit logging."""

import json
from datetime import datetime, timezone


def ensure_audit_table(db):
    """Create the audit table without deleting existing data."""

    db.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            target TEXT,
            status TEXT NOT NULL,
            details TEXT,
            created_at TEXT NOT NULL
        )
    """)


def record_action(
    db,
    action,
    target=None,
    status="success",
    details=None
):
    """Record an action using the Turso connection."""

    if not isinstance(action, str) or not action.strip():
        raise ValueError("A valid action is required.")

    if status not in {"success", "failed", "blocked"}:
        raise ValueError("Invalid audit status.")

    ensure_audit_table(db)

    safe_details = json.dumps(
        details if isinstance(details, dict) else {},
        ensure_ascii=False
    )

    db.execute("""
        INSERT INTO jarvis_audit_log (
            action,
            target,
            status,
            details,
            created_at
        )
        VALUES (?, ?, ?, ?, ?)
    """, (
        action.strip()[:100],
        str(target)[:500] if target is not None else None,
        status,
        safe_details[:4000],
        datetime.now(timezone.utc).isoformat()
    ))

    return True


class JarvisAudit:
    """JARVIS security audit logger."""

    @staticmethod
    def record(
        db,
        action,
        target=None,
        status="success",
        details=None
    ):
        return record_action(
            db,
            action,
            target,
            status,
            details
        )
