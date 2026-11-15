"""Isolated Flask backend for Playwright end-to-end tests.

This process imports the real application and serves its real routes/templates,
while replacing only external persistence/provider boundaries with in-memory
test doubles. It never reads production Turso credentials or contacts providers.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ["SECRET_KEY"] = "jarvis-browser-e2e-test-secret"
os.environ["JARVIS_SKIP_STARTUP"] = "1"
os.environ.pop("TURSO_DATABASE_URL", None)
os.environ.pop("TURSO_AUTH_TOKEN", None)
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("BREVO_API_KEY", None)

import app as jarvis


class BrowserTestCursor:
    """Minimal cursor for isolated browser tests; never touches real storage."""
    def fetchone(self):
        return None

    def fetchall(self):
        return []


class BrowserTestDatabase:
    """No-op persistence adapter used only by the local E2E Flask process."""
    def execute(self, _sql, _params=None):
        return BrowserTestCursor()


jarvis.get_db = lambda: BrowserTestDatabase()

conversation = []


def save_message(session_id, role, message):
    conversation.append({"role": role, "content": message})
    return True


jarvis.login_lock_status = lambda: (False, 0)
jarvis.current_auth_epoch = lambda: 1
jarvis.verify_pin = lambda pin: pin == "123456"
jarvis.clear_login_attempts = lambda: True
jarvis.record_failed_login = lambda: True
jarvis.shared_conversation_id = lambda: "browser-e2e-shared-session"
jarvis.create_server_session = (
    lambda session_id, expected_auth_epoch=None: "browser-e2e-server-token"
)
jarvis.is_server_session_valid = (
    lambda token: token == "browser-e2e-server-token"
)
jarvis.revoke_server_session = lambda token: token == "browser-e2e-server-token"
jarvis.log_audit = lambda *args, **kwargs: True
jarvis.get_session_id = lambda: "browser-e2e-shared-session"
jarvis.get_today_usage = lambda: {
    "requests": 1,
    "prompt_tokens": 5,
    "completion_tokens": 7,
    "total_tokens": 12,
    "reserved_completion_tokens": 0,
}
jarvis.get_history = lambda session_id: list(conversation)
jarvis.save_message = save_message
jarvis.extract_preference = lambda message: None
jarvis.preference_question = lambda message: None
jarvis.calculator_command = lambda message: None
jarvis.local_command = lambda message: None
jarvis.run_chat_orchestrator = lambda message, session_id: (
    "E2E assistant reply: " + message
)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    jarvis.app.run(
        host="127.0.0.1",
        port=port,
        debug=False,
        use_reloader=False,
        threaded=True,
    )
