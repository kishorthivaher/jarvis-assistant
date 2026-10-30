
import os
import re
import json
import ast
import math
import operator
import sqlite3
import secrets
import urllib.request
import urllib.error

from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify, session


# =====================================================
# FLASK CONFIGURATION
# =====================================================

app = Flask(__name__)

app.secret_key = os.environ.get(
    "FLASK_SECRET_KEY",
    "temporary-local-key-change-this"
)

app.permanent_session_lifetime = timedelta(days=365)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=(
        os.environ.get("COOKIE_SECURE", "false").lower() == "true"
    ),
    MAX_CONTENT_LENGTH=1024 * 1024
)

DB_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "jarvis_memory.db"
)


# =====================================================
# DATABASE
# =====================================================

def get_db():

    conn = sqlite3.connect(
        DB_PATH,
        timeout=20
    )

    conn.row_factory = sqlite3.Row

    return conn


def init_db():

    with get_db() as conn:

        conn.execute("PRAGMA journal_mode=WAL")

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
            CREATE INDEX IF NOT EXISTS idx_conversations_session
            ON conversations(session_id, id)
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


# =====================================================
# CONVERSATION MEMORY
# =====================================================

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

        # Keep latest 20 messages.

        conn.execute("""
            DELETE FROM conversations
            WHERE session_id = ?
            AND id NOT IN (
                SELECT id
                FROM conversations
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT 20
            )
        """, (
            session_id,
            session_id
        ))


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
            "parts": [
                {"text": row["message"]}
            ]
        }
        for row in rows
    ]


# =====================================================
# PERSONAL MEMORY
# =====================================================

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

    color_patterns = [
        r"(?:my favourite|my favorite|my fav)\s+colou?r\s+is\s+([a-zA-Z]+)",
        r"(?:enakku|enaku)\s+pidicha\s+colou?r\s+([a-zA-Z]+)",
        r"(?:enakku|enaku)\s+piditha\s+colou?r\s+([a-zA-Z]+)",
        r"pidicha\s+colou?r\s+([a-zA-Z]+)"
    ]

    for pattern in color_patterns:

        match = re.search(
            pattern,
            text,
            re.IGNORECASE
        )

        if match:

            color = match.group(1).capitalize()

            save_personal_memory(
                session_id,
                "favorite_color",
                color
            )

            break


# =====================================================
# MEMORY DISPLAY
# =====================================================

def format_memories(memories):

    if not memories:
        return "No personal preferences saved yet."

    return "\n".join(
        f"{key.replace('_', ' ').title()}: {value}"
        for key, value in memories.items()
    )


# =====================================================
# SAFE CALCULATOR
# =====================================================

ALLOWED_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.UAdd: operator.pos,
    ast.USub: operator.neg
}


def calculate_node(node):

    if isinstance(node, ast.Constant):

        if type(node.value) not in (int, float):
            raise ValueError("Invalid number")

        return node.value

    if isinstance(node, ast.BinOp):

        op_type = type(node.op)

        if op_type not in ALLOWED_OPERATORS:
            raise ValueError("Invalid operator")

        left = calculate_node(node.left)
        right = calculate_node(node.right)

        if abs(left) > 10**15 or abs(right) > 10**15:
            raise ValueError("Number too large")

        if op_type is ast.Pow:

            if abs(right) > 100:
                raise ValueError("Power too large")

        result = ALLOWED_OPERATORS[op_type](
            left,
            right
        )

        if not isinstance(result, (int, float)):
            raise ValueError("Invalid result")

        if not math.isfinite(result):
            raise ValueError("Invalid result")

        if abs(result) > 10**100:
            raise ValueError("Result too large")

        return result

    if isinstance(node, ast.UnaryOp):

        op_type = type(node.op)

        if op_type not in ALLOWED_OPERATORS:
            raise ValueError("Invalid operator")

        value = calculate_node(node.operand)

        return ALLOWED_OPERATORS[op_type](value)

    raise ValueError("Invalid expression")


def safe_calculate(text):

    expression = re.sub(
        r"^(calculate|calculator|what is)\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE
    )

    expression = (
        expression
        .replace("×", "*")
        .replace("÷", "/")
    )

    if len(expression) > 150:
        return None

    if not re.fullmatch(
        r"[0-9+\-*/().%\s]+",
        expression
    ):
        return None

    try:

        tree = ast.parse(
            expression,
            mode="eval"
        )

        result = calculate_node(tree.body)

        return str(result)

    except Exception:

        return None


# =====================================================
# LOCAL COMMANDS
# =====================================================

def answer_local(message):

    text = message.lower().strip()

    # Identity

    if any(word in text for word in [
        "who are you",
        "nee yaru",
        "un peru enna"
    ]):

        return "Naan JARVIS nanba, un personal assistant!"

    # User name

    if any(word in text for word in [
        "ennoda name enna",
        "en name enna",
        "what is my name",
        "what's my name"
    ]):

        return "Nanba, un name Kishor!"

    # Greeting

    if text in [
        "hi",
        "hello",
        "hey",
        "vanakkam",
        "hai"
    ]:

        return "Vanakkam nanba Kishor! Naan JARVIS. Enna help venum?"

    # Time

    if "time" in text or "mani enna" in text:

        return (
            "Ippo time: "
            + datetime.now().strftime("%I:%M %p")
        )

    # Date

    if any(word in text for word in [
        "today date",
        "what is the date",
        "innaiki enna date"
    ]):

        return (
            "Innaiki date: "
            + datetime.now().strftime("%d-%m-%Y")
        )

    # Help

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

    # Calculator

    if text.startswith((
        "calculate ",
        "calculator "
    )):

        result = safe_calculate(text)

        if result is not None:
            return "Answer: " + result

    # Direct mathematical expression

    if re.fullmatch(
        r"[0-9+\-*/().%\s]+",
        text
    ):

        result = safe_calculate(text)

        if result is not None:
            return "Answer: " + result

    return None


# =====================================================
# GROQ AI INTEGRATION
# =====================================================

def ask_groq(history, memories):

    api_key = os.environ.get("GROQ_API_KEY")

    if not api_key:

        return (
            "GROQ_API_KEY missing. "
            "Render Environment check pannunga."
        )

    model = os.environ.get(
        "GROQ_MODEL",
        "llama-3.3-70b-versatile"
    )

    url = "https://api.groq.com/openai/v1/chat/completions"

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
- Do not claim something was saved unless it is actually
  present in the personal memory provided to you.
- If the user changes a preference, use the latest value.
- Do not invent personal details.
- Call the user Kishor or use a natural friendly form of address.
- Respond in the language used by the user.
- Understand Tamil written in English letters (Tanglish).
- Be helpful, accurate and friendly.
- If you do not know something, say so honestly.
"""

    messages = [
        {
            "role": "system",
            "content": system_prompt
        }
    ]

    # Convert Gemini-style history into Groq format.

    for item in history:

        role = item.get("role")

        if role == "user":
            groq_role = "user"

        elif role in ("model", "assistant"):
            groq_role = "assistant"

        else:
            continue

        content = " ".join(
            part.get("text", "")
            for part in item.get("parts", [])
        )

        if content:

            messages.append({
                "role": groq_role,
                "content": content
            })

    data = {
        "model": model,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 2048,
        "stream": False
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
            "User-Agent": "JARVIS-Assistant/1.0"
        },
        method="POST"
    )

    try:

        with urllib.request.urlopen(
            req,
            timeout=60
        ) as response:

            result = json.loads(
                response.read().decode("utf-8")
            )

        choices = result.get("choices", [])

        if not choices:
            return "Groq response empty. Konjam neram kazhichu try pannunga."

        reply = choices[0].get(
            "message", {}
        ).get("content")

        if not isinstance(reply, str) or not reply.strip():

            return "Groq empty response. Again try pannunga."

        return reply.strip()

    except urllib.error.HTTPError as error:

        error_body = error.read().decode(
            "utf-8",
            errors="replace"
        )

        print(
            "Groq HTTP error:",
            error.code,
            error_body
        )

        if error.code == 401:
            return "Groq API key invalid. API key check pannunga."

        if error.code == 429:
            return "Groq API rate limit reached. Konjam neram wait pannunga."

        if error.code == 404:
            return "Groq model or API endpoint unavailable. GROQ_MODEL check pannunga."

        if error.code >= 500:
            return "Groq server problem. Konjam neram kazhichu try pannunga."

        return "Groq API error. Render Logs check pannunga."

    except urllib.error.URLError as error:

        print(
            "Groq connection error:",
            str(error)
        )

        return "Groq connect aagala. Internet connection check pannunga."

    except (json.JSONDecodeError, KeyError, IndexError) as error:

        print(
            "Groq response error:",
            str(error)
        )

        return "Groq response process panna mudiyala. Again try pannunga."

    except Exception as error:

        print(
            "Groq error:",
            str(error)
        )

        return "Groq AI error. Konjam neram kazhichu try pannunga."


# =====================================================
# WEBSITE HOME
# =====================================================

@app.route("/")
def home():

    return render_template("index.html")


# =====================================================
# CHAT API
# =====================================================

@app.route("/chat", methods=["POST"])
def chat():

    data = request.get_json(silent=True) or {}

    message = data.get("message", "")

    if not isinstance(message, str):

        return jsonify({
            "reply": "Invalid message format."
        }), 400

    message = message.strip()

    if not message:

        return jsonify({
            "reply": "Nanba, message type pannu!"
        }), 400

    if len(message) > 10000:

        return jsonify({
            "reply": "Message romba lengthy-ah irukku. Short-ah anuppu."
        }), 413

    session.permanent = True

    if "jarvis_session_id" not in session:

        session["jarvis_session_id"] = secrets.token_urlsafe(32)

    session_id = session["jarvis_session_id"]

    try:

        # Extract personal preferences.

        extract_personal_memory(
            session_id,
            message
        )

        # Save user message.

        save_message(
            session_id,
            "user",
            message
        )

        # Check local commands.

        local_reply = answer_local(message)

        if local_reply:

            save_message(
                session_id,
                "model",
                local_reply
            )

            return jsonify({
                "reply": local_reply
            })

        # Get conversation history.

        history = get_history(session_id)

        # Get personal memory.

        memories = get_personal_memory(session_id)

        # Ask Groq AI.

        reply = ask_groq(
            history,
            memories
        )

        # Save assistant response.

        save_message(
            session_id,
            "model",
            reply
        )

        return jsonify({
            "reply": reply
        })

    except sqlite3.Error as error:

        print(
            "Database error:",
            str(error)
        )

        return jsonify({
            "reply": "JARVIS database error. Konjam neram kazhichu try pannunga."
        }), 500

    except Exception as error:

        print(
            "Chat error:",
            str(error)
        )

        return jsonify({
            "reply": "JARVIS internal error. Again try pannunga."
        }), 500


# =====================================================
# HEALTH CHECK
# =====================================================

@app.route("/health")
def health():

    return jsonify({
        "status": "online",
        "assistant": "JARVIS",
        "ai": "Groq",
        "time": datetime.now().isoformat()
    })


# =====================================================
# START APPLICATION
# =====================================================

init_db()


if __name__ == "__main__":

    port = int(
        os.environ.get("PORT", 5000)
    )

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False
    )
