"""Safe execution of AI-generated reminder management actions."""

import json
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

from automation.manager import AutomationManager


_MARKER_RE = re.compile(
    r"<JARVIS_ACTION>\\s*(\\{.*?\\})\\s*</JARVIS_ACTION>",
    re.IGNORECASE | re.DOTALL,
)


def _normalise_title(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    value = re.sub(r"[^\\w\\s]", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def _format_task(task, timezone):
    due = datetime.fromtimestamp(int(task["due_at"]), timezone)
    recurrence = task.get("recurrence", "none")
    suffix = " (daily)" if recurrence == "daily" else " (weekly)" if recurrence == "weekly" else ""
    return f"- {task['title']} — {due.strftime('%d %b %Y, %I:%M %p')} — {task['status']}{suffix}"


def process_ai_automation_action(reply, db, timezone=None):
    """Execute allowlisted actions; title changes require one exact unique match."""
    if not isinstance(reply, str):
        return reply
    match = _MARKER_RE.search(reply)
    if not match:
        return reply
    try:
        action = json.loads(match.group(1))
    except (TypeError, ValueError):
        return "Boss, reminder request details clear-a illa. Konjam clarify pannunga."
    if not isinstance(action, dict):
        return "Boss, reminder request-ai safe-a process panna mudiyala."

    manager = AutomationManager(db)
    action_name = action.get("action")

    if action_name == "list_reminders":
        tasks = [
            task for task in manager.list_tasks()
            if task.get("status") in {"pending", "notified"}
        ]
        if not tasks:
            return "Boss, ippo active reminders edhuvum illa."
        zone = timezone or ZoneInfo("Asia/Kolkata")
        return "Boss, unga active reminders:\\n" + "\\n".join(
            _format_task(task, zone) for task in tasks[:30]
        )

    if action_name not in {"cancel_reminder", "reschedule_reminder"}:
        return "Boss, andha reminder action support illa."

    title = action.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > 160:
        return "Boss, endha reminder-nu title sollunga."
    target = _normalise_title(title)
    candidates = [
        task for task in manager.list_tasks()
        if task.get("status") in {"pending", "notified"}
        and _normalise_title(task.get("title")) == target
    ]
    if not candidates:
        return f'Boss, "{title.strip()}"-nu active reminder kidaikkala. Reminder list ketu check pannunga.'
    if len(candidates) != 1:
        return f'Boss, "{title.strip()}" title-la multiple reminders irukku. Date/time solli identify pannunga.'

    task = candidates[0]
    if action_name == "cancel_reminder":
        changed = manager.update_status(task["task_id"], "cancel")
        if not changed:
            return "Boss, andha reminder already close aayiduchu; change pannala."
        return f'Okay Boss, "{task["title"]}" reminder cancel panniten.'

    due_at = action.get("due_at")
    if not isinstance(due_at, str) or len(due_at) > 64:
        return "Boss, pudhu date/time exact-a sollunga."
    try:
        changed = manager.reschedule_task(task["task_id"], due_at)
    except ValueError:
        return "Boss, pudhu date/time valid future time-a sollunga."
    if not changed:
        return "Boss, andha reminder already close aayiduchu; reschedule pannala."
    updated = next(
        item for item in manager.list_tasks()
        if item.get("task_id") == task["task_id"]
    )
    zone = timezone or ZoneInfo("Asia/Kolkata")
    due = datetime.fromtimestamp(int(updated["due_at"]), zone)
    return (
        f'Okay Boss, "{task["title"]}" reminder reschedule panniten. '
        f'New time: {due.strftime("%d %b %Y, %I:%M %p")} IST.'
    )
