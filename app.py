
import os
import re
import json
import sqlite3
import secrets
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify, session

app = Flask(__name__)

app.secret_key = os.environ.get(
    "FLASK_SECRET_KEY",
    "temporary-local-key-change-this"
)

app.permanent_session_lifetime = timedelta(days=365)

DB_PATH = os.path.join(os.path.dirname(__file__), "jarvis_memory.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)


def save_message(session_id, role, message):
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO conversations
            (session_id, role, message, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                session_id,
                role,
                message,
                datetime.now().isoformat()
            )
        )

        # Keep only the latest 20 messages for this browser session
        conn.execute(
            """
            DELETE FROM conversations
            WHERE session_id = ?
            AND id NOT IN (
                SELECT id FROM conversations
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT 20
            )
            """,
            (session_id, session_id)
        )


def get_history(session_id):
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT role, message FROM conversations
            WHERE session_id = ?
            ORDER BY id ASC
            """,
            (session_id,)
        ).fetchall()

    return [
        {"role": row["role"], "parts": [{"text": row["message"]}]}
        for row in rows
    ]


def safe_calculate(text):
    expression = re.sub(
        r"^(calculate|calculator|what is)\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE
    )
    expression = expression.replace("×", "*").replace("÷", "/")

    if not re.fullmatch(r"[0-9+\-*/().%\s]+", expression):
        return None

    try:
        result = eval(expression, {"__builtins__": {}}, {})
        return str(result)
    except Exception:
        return None


def answer_local(message):
    text = message.lower().strip()

    if any(word in text for word in [
        "who are you", "nee yaru", "un peru enna"
    ]):
        return "Naan JARVIS nanba, un personal assistant!"

    if any(word in text for word in [
        "ennoda name enna", "en name enna",
        "what is my name", "what's my name", "my name"
    ]):
        return "Nanba, un name Kishor!"

    if text in ["hi", "hello", "hey", "vanakkam", "hai"]:
        return "Vanakkam nanba Kishor! Naan JARVIS. Enna help venum?"

    if "time" in text or "mani enna" in text:
        return "Ippo time: " + datetime.now().strftime("%I:%M %p")

    if "date" in text or "today date" in text or "innaiki enna date" in text:
        return "Innaiki date: " + datetime.now().strftime("%d-%m-%Y")

    if text in ["help", "what can you do", "nee enna pannuva"]:
        return (
            "Nanba, naan questions-ku answer solluven, "
            "time/date solluven, calculations pannuven. "
            "Innum features add pannalam!"
        )

    if text.startswith(("calculate ", "calculator ")):
        result = safe_calculate(text)
        if result is not None:
            return "Answer: " + result

    if re.fullmatch(r"[0-9+\-*/().%\s]+", text):
        result = safe_calculate(text)
        if result is not None:
            return "Answer: " + result

    return None


def ask_gemini(history):
    api_key = os.environ.get("GEMINI_API_KEY")

    if not api_key:
        return "GEMINI_API_KEY missing. Render Environment check pannunga."

    url = (
        "https://generativelanguage.googleapis.com/v1beta/"
        "models/gemini-3.5-flash:generateContent?key=" + api_key
    )

    data = {
        "system_instruction": {
            "parts": [{
                "text": (
                    "You are JARVIS, a friendly personal assistant. "
                    "Reply clearly and naturally. "
                    "Understand Tamil, Tanglish and English. "
                    "The user's name is Kishor. "
                    "Use the previous conversation to understand context."
                )
            }]
        },
        "contents": history
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))

        return result["candidates"][0]["content"]["parts"][0]["text"]

    except urllib.error.HTTPError as error:
        error_body = error.read().decode("utf-8", errors="replace")
        print("Gemini HTTP error:", error.code, error_body)
        return "Google Gemini API error. Render Logs check pannunga."

    except Exception as error:
        print("Gemini error:", str(error))
        return "Gemini connect aagala. Konjam neram kazhichu try pannunga."


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True) or {}
    message = data.get("message", "").strip()

    if not message:
        return jsonify({"reply": "Nanba, message type pannu!"})

    session.permanent = True

    if "jarvis_session_id" not in session:
        session["jarvis_session_id"] = secrets.token_urlsafe(24)

    session_id = session["jarvis_session_id"]

    # Save the user's new message
    save_message(session_id, "user", message)

    # Local commands
    local_reply = answer_local(message)

    if local_reply:
        save_message(session_id, "model", local_reply)
        return jsonify({"reply": local_reply})

    # Send previous conversation + current message to Gemini
    history = get_history(session_id)
    reply = ask_gemini(history)

    save_message(session_id, "model", reply)

    return jsonify({"reply": reply})


init_db()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
