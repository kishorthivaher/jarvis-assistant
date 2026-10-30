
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

DB_PATH = os.path.join(
    os.path.dirname(__file__),
    "jarvis_memory.db"
)


# ---------------- DATABASE ----------------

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

        conn.execute("""
            CREATE TABLE IF NOT EXISTS personal_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                memory_key TEXT NOT NULL,
                memory_value TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(session_id, memory_key)
            )
        """)


# ---------------- CONVERSATION MEMORY ----------------

def save_message(session_id, role, message):
    with get_db() as conn:

        conn.execute("""
            INSERT INTO conversations
            (session_id, role, message, created_at)
            VALUES (?, ?, ?, ?)
        """, (
            session_id,
            role,
            message,
            datetime.now().isoformat()
        ))

        conn.execute("""
            DELETE FROM conversations
            WHERE session_id = ?
            AND id NOT IN (
                SELECT id FROM conversations
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT 20
            )
        """, (session_id, session_id))


def get_history(session_id):
    with get_db() as conn:

        rows = conn.execute("""
            SELECT role, message
            FROM conversations
            WHERE session_id = ?
            ORDER BY id ASC
        """, (session_id,)).fetchall()

    return [
        {
            "role": row["role"],
            "parts": [{"text": row["message"]}]
        }
        for row in rows
    ]


# ---------------- PERSONAL MEMORY ----------------

def save_personal_memory(session_id, key, value):
    with get_db() as conn:

        conn.execute("""
            INSERT INTO personal_memory
            (session_id, memory_key, memory_value, updated_at)
            VALUES (?, ?, ?, ?)

            ON CONFLICT(session_id, memory_key)
            DO UPDATE SET
                memory_value = excluded.memory_value,
                updated_at = excluded.updated_at
        """, (
            session_id,
            key,
            value,
            datetime.now().isoformat()
        ))


def get_personal_memory(session_id):
    with get_db() as conn:

        rows = conn.execute("""
            SELECT memory_key, memory_value
            FROM personal_memory
            WHERE session_id = ?
        """, (session_id,)).fetchall()

    return {
        row["memory_key"]: row["memory_value"]
        for row in rows
    }


def extract_personal_memory(session_id, message):
    text = message.strip()

    # Favourite colour detection
    color_patterns = [
        r"(?:my favourite|my favorite|my fav)\s+colou?r\s+is\s+([a-zA-Z]+)",
        r"(?:enakku|enaku)\s+pidicha\s+colou?r\s+([a-zA-Z]+)",
        r"(?:enakku|enaku)\s+piditha\s+colou?r\s+([a-zA-Z]+)",
        r"pidicha\s+colou?r\s+([a-zA-Z]+)"
    ]

    for pattern in color_patterns:
        match = re.search(pattern, text, re.IGNORECASE)

        if match:
            color = match.group(1).capitalize()
            save_personal_memory(
                session_id,
                "favorite_color",
                color
            )
            break


# ---------------- MEMORY DISPLAY ----------------

def format_memories(memories):
    if not memories:
        return "No personal preferences saved yet."

    return "\n".join(
        f"{key.replace('_', ' ').title()}: {value}"
        for key, value in memories.items()
    )


# ---------------- CALCULATOR ----------------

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
        result = eval(
            expression,
            {"__builtins__": {}},
            {}
        )
        return str(result)

    except Exception:
        return None


# ---------------- LOCAL COMMANDS ----------------

def answer_local(message):

    text = message.lower().strip()

    if any(word in text for word in [
        "who are you",
        "nee yaru",
        "un peru enna"
    ]):
        return "Naan JARVIS nanba, un personal assistant!"

    if any(word in text for word in [
        "ennoda name enna",
        "en name enna",
        "what is my name",
        "what's my name"
    ]):
        return "Nanba, un name Kishor!"

    if text in [
        "hi", "hello", "hey",
        "vanakkam", "hai"
    ]:
        return "Vanakkam nanba Kishor! Naan JARVIS. Enna help venum?"

    if "time" in text or "mani enna" in text:
        return "Ippo time: " + datetime.now().strftime("%I:%M %p")

    if any(word in text for word in [
        "today date",
        "what is the date",
        "innaiki enna date"
    ]):
        return "Innaiki date: " + datetime.now().strftime("%d-%m-%Y")

    if text in [
        "help",
        "what can you do",
        "nee enna pannuva"
    ]:
        return (
            "Nanba, naan questions-ku answer solluven, "
            "time/date solluven, calculations pannuven. "
            "Un preferences-um remember pannippen!"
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


# ---------------- GEMINI AI ----------------

def ask_gemini(history, memories):

    api_key = os.environ.get("GEMINI_API_KEY")

    if not api_key:
        return "GEMINI_API_KEY missing. Render Environment check pannunga."

    url = (
        "https://generativelanguage.googleapis.com/v1beta/"
        "models/gemini-3.5-flash:generateContent?key="
        + api_key
    )

    memory_text = format_memories(memories)

    system_prompt = f"""
You are JARVIS, Kishor's friendly personal assistant.

Understand Tamil, Tanglish and English.

Reply naturally and conversationally.
Use the previous conversation to understand context.

USER PERSONAL MEMORY:
{memory_text}

IMPORTANT RULES:
- Use saved personal preferences when relevant.
- If the user tells you a new preference, respond naturally.
- Never say "I have saved it", "I noted it down",
  "Memory-la save panniten" or similar phrases.
- Do not claim something was saved unless it is actually present
  in the personal memory provided to you.
- If the user changes a preference, use the latest value.
- Do not invent personal details.
- Call the user Kishor or use a natural friendly form of address.
"""

    data = {
        "system_instruction": {
            "parts": [
                {"text": system_prompt}
            ]
        },
        "contents": history
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={
            "Content-Type": "application/json"
        },
        method="POST"
    )

    try:

        with urllib.request.urlopen(req, timeout=60) as response:

            result = json.loads(
                response.read().decode("utf-8")
            )

        return result["candidates"][0]["content"]["parts"][0]["text"]

    except urllib.error.HTTPError as error:

        error_body = error.read().decode(
            "utf-8",
            errors="replace"
        )

        print("Gemini HTTP error:", error.code, error_body)

        return "Google Gemini API error. Render Logs check pannunga."

    except Exception as error:

        print("Gemini error:", str(error))

        return "Gemini connect aagala. Konjam neram kazhichu try pannunga."


# ---------------- WEBSITE ----------------

@app.route("/")
def home():
    return render_template("index.html")


# ---------------- CHAT ----------------

@app.route("/chat", methods=["POST"])
def chat():

    data = request.get_json(silent=True) or {}

    message = data.get("message", "").strip()

    if not message:
        return jsonify({
            "reply": "Nanba, message type pannu!"
        })

    session.permanent = True

    if "jarvis_session_id" not in session:

        session["jarvis_session_id"] = secrets.token_urlsafe(24)

    session_id = session["jarvis_session_id"]

    # Save personal preferences silently
    extract_personal_memory(session_id, message)

    # Save conversation
    save_message(session_id, "user", message)

    # Local commands
    local_reply = answer_local(message)

    if local_reply:

        save_message(session_id, "model", local_reply)

        return jsonify({
            "reply": local_reply
        })

    # Get conversation history
    history = get_history(session_id)

    # Get permanent personal preferences
    memories = get_personal_memory(session_id)

    # Ask Gemini
    reply = ask_gemini(history, memories)

    save_message(session_id, "model", reply)

    return jsonify({
        "reply": reply
    })


# ---------------- START ----------------

init_db()


if __name__ == "__main__":

    port = int(os.environ.get("PORT", 5000))

    app.run(
        host="0.0.0.0",
        port=port
    )
