
import os
import re
import ast
import operator
import secrets
import requests

from datetime import datetime
from zoneinfo import ZoneInfo
from flask import Flask, render_template, request, jsonify, session


# =========================================================
# FLASK CONFIGURATION
# =========================================================

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY",
    "change-this-secret-key-in-render"
)

app.config["PERMANENT_SESSION_LIFETIME"] = 60 * 60 * 24 * 365

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL = os.environ.get(
    "GROQ_MODEL",
    "llama-3.3-70b-versatile"
)

TURSO_DATABASE_URL = os.environ.get(
    "TURSO_DATABASE_URL", ""
).replace("libsql://", "https://").rstrip("/")

TURSO_AUTH_TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "")

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

REQUEST_LIMIT = int(os.environ.get("REQUEST_LIMIT", "1000"))
TOKEN_LIMIT = int(os.environ.get("TOKEN_LIMIT", "200000"))

IST = ZoneInfo("Asia/Kolkata")


# =========================================================
# TIME HELPERS
# =========================================================

def current_time():
    return datetime.now(IST)


def today_string():
    return current_time().strftime("%Y-%m-%d")


# =========================================================
# TURSO HTTP PIPELINE
# =========================================================

def execute_turso_sql(statement, params=None):

    if not TURSO_DATABASE_URL or not TURSO_AUTH_TOKEN:
        raise Exception("Turso credentials missing")

    if params is None:
        params = []

    url = f"{TURSO_DATABASE_URL}/v2/pipeline"

    headers = {
        "Authorization": f"Bearer {TURSO_AUTH_TOKEN}",
        "Content-Type": "application/json"
    }

    formatted_params = []

    for value in params:

        if value is None:
            formatted_params.append({"type": "null"})

        elif isinstance(value, bool):
            formatted_params.append({
                "type": "integer",
                "value": "1" if value else "0"
            })

        elif isinstance(value, int):
            formatted_params.append({
                "type": "integer",
                "value": str(value)
            })

        elif isinstance(value, float):
            formatted_params.append({
                "type": "float",
                "value": str(value)
            })

        else:
            formatted_params.append({
                "type": "text",
                "value": str(value)
            })

    payload = {
        "requests": [
            {
                "type": "execute",
                "stmt": {
                    "sql": statement,
                    "args": formatted_params
                }
            },
            {"type": "close"}
        ]
    }

    response = requests.post(
        url,
        json=payload,
        headers=headers,
        timeout=15
    )

    response.raise_for_status()

    result_json = response.json()
    result = result_json["results"][0]

    if result.get("type") == "error":
        raise Exception(
            result.get("error", {}).get(
                "message", "Unknown Turso SQL error"
            )
        )

    return result["response"]["result"]


class TursoCursor:

    def __init__(self, data):

        self.cols = [
            col["name"]
            for col in data.get("cols", [])
        ]

        self.rows = data.get("rows", [])

    def fetchall(self):

        output = []

        for row in self.rows:

            item = {}

            for index, value in enumerate(row):

                name = self.cols[index]

                value_type = value.get("type")
                raw_value = value.get("value")

                if raw_value is None:
                    parsed_value = None

                elif value_type == "integer":
                    parsed_value = int(raw_value)

                elif value_type == "float":
                    parsed_value = float(raw_value)

                else:
                    parsed_value = raw_value

                item[name] = parsed_value

            output.append(item)

        return output

    def fetchone(self):

        rows = self.fetchall()
        return rows[0] if rows else None


class TursoConnection:

    def execute(self, sql, params=None):

        result = execute_turso_sql(sql, params)
        return TursoCursor(result)


def get_db():
    return TursoConnection()


# =========================================================
# DATABASE INITIALIZATION
# =========================================================

def init_db():

    conn = get_db()

    # Existing personal_memory table is never dropped.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS personal_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memory_key TEXT UNIQUE,
            memory_value TEXT
        )
    """)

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
        CREATE TABLE IF NOT EXISTS api_usage (
            usage_date TEXT PRIMARY KEY,
            requests INTEGER NOT NULL DEFAULT 0,
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            total_tokens INTEGER NOT NULL DEFAULT 0
        )
    """)

    print("JARVIS Turso database initialized.")


def get_memory_columns():

    rows = get_db().execute(
        "PRAGMA table_info(personal_memory)"
    ).fetchall()

    return {
        row["name"]: row
        for row in rows
    }


# =========================================================
# GLOBAL MEMORY SYSTEM
# =========================================================

def save_memory(key, value):

    try:

        columns = get_memory_columns()

        if (
            "memory_key" not in columns
            or "memory_value" not in columns
        ):
            raise Exception("Unexpected personal_memory schema")

        names = []
        values = []

        # Supports old tables with or without session_id.
        if "session_id" in columns:
            names.append("session_id")
            values.append("shared")

        names.extend(["memory_key", "memory_value"])
        values.extend([key, value])

        if "updated_at" in columns:
            names.append("updated_at")
            values.append(current_time().isoformat())

        placeholders = ", ".join(["?"] * len(values))
        column_sql = ", ".join(names)

        updates = [
            "memory_value = excluded.memory_value"
        ]

        if "session_id" in columns:
            updates.append(
                "session_id = excluded.session_id"
            )

        if "updated_at" in columns:
            updates.append(
                "updated_at = excluded.updated_at"
            )

        update_sql = ", ".join(updates)

        sql = f"""
            INSERT INTO personal_memory ({column_sql})
            VALUES ({placeholders})
            ON CONFLICT DO UPDATE SET {update_sql}
        """

        get_db().execute(sql, values)

        return True

    except Exception as error:

        print("Memory save error:", error)
        return False


def get_memories():

    try:

        columns = get_memory_columns()

        if not columns:
            raise Exception("personal_memory table not found")

        rows = get_db().execute("""
            SELECT memory_key, memory_value
            FROM personal_memory
            ORDER BY rowid ASC
        """).fetchall()

        memories = {}

        for row in rows:

            if row.get("memory_key"):
                memories[row["memory_key"]] = row.get(
                    "memory_value"
                )

        return memories

    except Exception as error:

        print("Memory retrieval error:", error)
        return {}


# =========================================================
# PREFERENCE EXTRACTION
# =========================================================

PREFERENCE_CATEGORIES = {
    "movie": "favorite_movie",
    "actor": "favorite_actor",
    "bike": "favorite_bike",
    "car": "favorite_car",
    "colour": "favorite_colour",
    "color": "favorite_colour",
    "food": "favorite_food",
    "phone": "favorite_phone",
    "game": "favorite_game",
    "sport": "favorite_sport",
    "team": "favorite_team"
}


def extract_preference(message):

    pattern = (
        r"\bmy\s+"
        r"(?:favorite|favourite|fav|favoutre|favourtie)\s+"
        r"(movie|actor|bike|car|colour|color|food|phone|game|sport|team)"
        r"\s*(?:is|=|:)\s*(.+?)\s*[.!?]*$"
    )

    match = re.search(
        pattern,
        message,
        re.IGNORECASE
    )

    if match:

        category = match.group(1).lower()
        value = match.group(2).strip()

        key = PREFERENCE_CATEGORIES.get(category)

        if key and value:
            return key, value

    # Example: my favourite movie Singam

    pattern_without_is = (
        r"\bmy\s+"
        r"(?:favorite|favourite|fav|favoutre|favourtie)\s+"
        r"(movie|actor|bike|car|colour|color|food|phone|game|sport|team)"
        r"\s+([a-zA-Z0-9][a-zA-Z0-9\s'-]*)$"
    )

    match = re.search(
        pattern_without_is,
        message,
        re.IGNORECASE
    )

    if match:

        category = match.group(1).lower()
        value = match.group(2).strip()

        key = PREFERENCE_CATEGORIES.get(category)

        if key and value:
            return key, value

    # Example: my name is Kishor

    name_match = re.search(
        r"\bmy name is\s+(.+?)\s*[.!?]*$",
        message,
        re.IGNORECASE
    )

    if name_match:

        value = name_match.group(1).strip()

        if value:
            return "user_name", value

    return None


def migrate_legacy_memories():

    old_memories = get_memories()

    for old_key, old_value in old_memories.items():

        if not old_value:
            continue

        if old_key.startswith(("pref_", "memory_")):

            extracted = extract_preference(
                str(old_value)
            )

            if extracted:

                key, value = extracted
                save_memory(key, value)


def preference_question(message):

    # Handles what's, whats, what is and spelling mistakes.

    pattern = (
        r"\b(?:what(?:'s|s)?|what\s+is|tell me)\s+"
        r"(?:my\s+)?"
        r"(?:favorite|favourite|fav|favoutre|favourtie)\s+"
        r"(movie|actor|bike|car|colour|color|food|phone|game|sport|team)\b"
    )

    match = re.search(
        pattern,
        message,
        re.IGNORECASE
    )

    if match:

        category = match.group(1).lower()

        return PREFERENCE_CATEGORIES.get(category)

    return None


def build_memory_context():

    memories = get_memories()

    if not memories:
        return "No saved memories yet."

    return "\n".join(
        f"- {key}: {value}"
        for key, value in memories.items()
    )


# =========================================================
# CONVERSATION HISTORY
# =========================================================

def get_session_id():

    session.permanent = True

    if "jarvis_session_id" not in session:
        session["jarvis_session_id"] = secrets.token_urlsafe(32)

    return session["jarvis_session_id"]


def save_message(session_id, role, message):

    try:

        get_db().execute("""
            INSERT INTO conversations (
                session_id,
                role,
                message,
                created_at
            )
            VALUES (?, ?, ?, ?)
        """, (
            session_id,
            role,
            message,
            current_time().isoformat()
        ))

        # Keep latest 20 messages per browser session.

        get_db().execute("""
            DELETE FROM conversations
            WHERE session_id = ?
            AND id NOT IN (
                SELECT id
                FROM conversations
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT 20
            )
        """, (session_id, session_id))

    except Exception as error:

        print("Conversation save error:", error)


def get_history(session_id):

    try:

        rows = get_db().execute("""
            SELECT role, message
            FROM conversations
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT 20
        """, (session_id,)).fetchall()

        rows.reverse()

        return [
            {
                "role": row["role"],
                "content": row["message"]
            }
            for row in rows
        ]

    except Exception as error:

        print("History error:", error)
        return []


# =========================================================
# SAFE CALCULATOR
# =========================================================

BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow
}

UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg
}


def safe_calculate(expression):

    expression = expression.replace("×", "*")
    expression = expression.replace("÷", "/")
    expression = expression.replace(",", "")

    if not re.fullmatch(r"[0-9+\-*/().%\s]+", expression):
        raise ValueError("Invalid calculation")

    tree = ast.parse(expression, mode="eval")

    def evaluate(node):

        if isinstance(node, ast.Expression):
            return evaluate(node.body)

        if isinstance(node, ast.Constant):

            if type(node.value) in (int, float):
                return node.value

            raise ValueError("Invalid number")

        if isinstance(node, ast.BinOp):

            operator_type = type(node.op)

            if operator_type not in BINARY_OPERATORS:
                raise ValueError("Unsupported operator")

            left = evaluate(node.left)
            right = evaluate(node.right)

            if operator_type is ast.Pow and abs(right) > 100:
                raise ValueError("Power too large")

            result = BINARY_OPERATORS[operator_type](
                left, right
            )

            if abs(result) > 1e100:
                raise ValueError("Result too large")

            return result

        if isinstance(node, ast.UnaryOp):

            operator_type = type(node.op)

            if operator_type not in UNARY_OPERATORS:
                raise ValueError("Unsupported operator")

            return UNARY_OPERATORS[operator_type](
                evaluate(node.operand)
            )

        raise ValueError("Invalid expression")

    return evaluate(tree)


def calculator_command(message):

    text = message.strip()

    prefixes = [
        "calculate ",
        "calculator ",
        "what is ",
        "what's "
    ]

    lower = text.lower()

    for prefix in prefixes:

        if lower.startswith(prefix):
            text = text[len(prefix):].strip()
            break

    if not re.search(r"\d", text):
        return None

    if not re.fullmatch(
        r"[0-9+\-*/().%×÷,\s]+",
        text
    ):
        return None

    try:

        result = safe_calculate(text)
        return f"Answer: {result}"

    except Exception:

        return None


# =========================================================
# LOCAL COMMANDS
# =========================================================

def local_command(message):

    text = message.strip().lower()

    if text in ["hi", "hello", "hey", "vanakkam"]:
        return "Vanakkam Boss! How can I help you today?"

    if any(x in text for x in [
        "who are you",
        "your name",
        "introduce yourself"
    ]):
        return "I am JARVIS, your personal AI assistant, Boss."

    if any(x in text for x in [
        "my name",
        "who am i"
    ]):

        memories = get_memories()
        name = memories.get("user_name")

        if name:
            return f"Your name is {name}, Boss."

        return "You haven't told me your name yet, Boss."

    if "time" in text:

        return (
            "Current time is "
            + current_time().strftime("%I:%M %p")
            + ", Boss."
        )

    if "date" in text or "today" in text:

        return (
            "Today's date is "
            + current_time().strftime("%d-%m-%Y")
            + ", Boss."
        )

    if text in ["help", "commands", "what can you do"]:

        return (
            "Boss, I can chat with you, remember your preferences, "
            "calculate numbers, tell time and date, and continue "
            "your conversation history."
        )

    return None


# =========================================================
# API USAGE TRACKING
# =========================================================

def record_usage(
    prompt_tokens,
    completion_tokens,
    total_tokens
):

    try:

        get_db().execute("""
            INSERT INTO api_usage (
                usage_date,
                requests,
                prompt_tokens,
                completion_tokens,
                total_tokens
            )
            VALUES (?, 1, ?, ?, ?)

            ON CONFLICT(usage_date)
            DO UPDATE SET
                requests = requests + 1,
                prompt_tokens = prompt_tokens + excluded.prompt_tokens,
                completion_tokens = completion_tokens + excluded.completion_tokens,
                total_tokens = total_tokens + excluded.total_tokens
        """, (
            today_string(),
            prompt_tokens,
            completion_tokens,
            total_tokens
        ))

    except Exception as error:

        print("Usage tracking error:", error)


def get_today_usage():

    row = get_db().execute("""
        SELECT
            requests,
            prompt_tokens,
            completion_tokens,
            total_tokens
        FROM api_usage
        WHERE usage_date = ?
    """, (today_string(),)).fetchone()

    if not row:

        return {
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0
        }

    return row


# =========================================================
# GROQ AI
# =========================================================

def ask_groq(user_message, session_id):

    if not GROQ_API_KEY:
        raise Exception("GROQ_API_KEY is missing")

    history = get_history(session_id)

    # Avoid sending the latest user message twice.
    if (
        history
        and history[-1]["role"] == "user"
        and history[-1]["content"] == user_message
    ):
        history.pop()

    memory_context = build_memory_context()

    system_prompt = (
        "You are JARVIS, a friendly personal AI assistant.\n"
        "Address the user as Boss.\n"
        "Speak in a natural mix of English, Tamil and Tanglish.\n"
        "You have access to the user's permanent shared memory.\n"
        "Use stored facts accurately. Never invent personal facts.\n"
        "If a fact is not stored, honestly say you do not know.\n\n"
        "Permanent shared memories:\n"
        f"{memory_context}"
    )

    messages = [
        {
            "role": "system",
            "content": system_prompt
        }
    ]

    for item in history:

        if item["role"] in ["user", "assistant"]:

            messages.append({
                "role": item["role"],
                "content": item["content"]
            })

    messages.append({
        "role": "user",
        "content": user_message
    })

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": GROQ_MODEL,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 700
    }

    response = requests.post(
        GROQ_URL,
        headers=headers,
        json=payload,
        timeout=45
    )

    response.raise_for_status()

    result = response.json()

    reply = result["choices"][0]["message"]["content"]

    usage = result.get("usage", {})

    prompt_tokens = int(usage.get("prompt_tokens", 0))
    completion_tokens = int(usage.get("completion_tokens", 0))

    total_tokens = int(
        usage.get(
            "total_tokens",
            prompt_tokens + completion_tokens
        )
    )

    record_usage(
        prompt_tokens,
        completion_tokens,
        total_tokens
    )

    return reply


# =========================================================
# FLASK ROUTES
# =========================================================

@app.route("/")
def index():

    get_session_id()
    return render_template("index.html")


@app.route("/health")
def health():

    try:

        result = get_db().execute(
            "SELECT 1 AS ok"
        ).fetchone()

        if not result or result.get("ok") != 1:
            raise Exception("Database test failed")

        return jsonify({
            "status": "healthy",
            "database": "Turso connected",
            "ai": (
                "Groq configured"
                if GROQ_API_KEY
                else "Groq API key missing"
            ),
            "memory": "Global shared memory enabled",
            "history": "Enabled"
        })

    except Exception as error:

        return jsonify({
            "status": "unhealthy",
            "database": "Connection failed",
            "error": str(error)
        }), 500


@app.route("/usage")
def usage():

    try:

        data = get_today_usage()

        requests_used = data["requests"]
        tokens_used = data["total_tokens"]

        percentage = (
            round((tokens_used / TOKEN_LIMIT) * 100, 2)
            if TOKEN_LIMIT > 0 else 0
        )

        return jsonify({
            "date": today_string(),
            "requests": requests_used,
            "request_limit": REQUEST_LIMIT,
            "remaining_requests": max(
                0, REQUEST_LIMIT - requests_used
            ),
            "prompt_tokens": data["prompt_tokens"],
            "completion_tokens": data["completion_tokens"],
            "total_tokens": tokens_used,
            "token_limit": TOKEN_LIMIT,
            "remaining_tokens": max(
                0, TOKEN_LIMIT - tokens_used
            ),
            "token_percentage": percentage
        })

    except Exception as error:

        return jsonify({
            "error": str(error)
        }), 500


@app.route("/chat", methods=["POST"])
def chat():

    data = request.get_json(silent=True) or {}

    user_message = str(
        data.get("message", "")
    ).strip()

    if not user_message:

        return jsonify({
            "reply": "Please type a message, Boss."
        })

    session_id = get_session_id()

    # Save user message.
    save_message(
        session_id,
        "user",
        user_message
    )

    # 1. Save a specific preference.

    extracted = extract_preference(user_message)

    if extracted:

        key, value = extracted

        if save_memory(key, value):

            category = key.replace(
                "favorite_", ""
            ).replace("_", " ")

            reply = (
                f"Got it Boss! I saved your {category} "
                f"as {value}. I'll remember it across your devices."
            )

            save_message(session_id, "assistant", reply)

            return jsonify({"reply": reply})

        return jsonify({
            "reply": "Boss, I couldn't save that memory. Please try again."
        }), 500

    # 2. Answer favourite questions directly from Turso.

    requested_key = preference_question(user_message)

    if requested_key:

        memories = get_memories()
        value = memories.get(requested_key)

        category = requested_key.replace(
            "favorite_", ""
        ).replace("_", " ")

        if value:

            reply = (
                f"Your favourite {category} is {value}, Boss."
            )

        else:

            reply = (
                f"Boss, you haven't told me your favourite "
                f"{category} yet."
            )

        save_message(session_id, "assistant", reply)

        return jsonify({"reply": reply})

    # 3. Safe calculator.

    calculation = calculator_command(user_message)

    if calculation:

        save_message(
            session_id,
            "assistant",
            calculation
        )

        return jsonify({"reply": calculation})

    # 4. Local commands.

    local_reply = local_command(user_message)

    if local_reply:

        save_message(
            session_id,
            "assistant",
            local_reply
        )

        return jsonify({"reply": local_reply})

    # 5. Groq AI.

    try:

        reply = ask_groq(
            user_message,
            session_id
        )

        save_message(
            session_id,
            "assistant",
            reply
        )

        return jsonify({"reply": reply})

    except Exception as error:

        print("Groq error:", error)

        reply = (
            "Sorry Boss, AI connection-la problem irukku. "
            "Konjam neram kazhithu try pannunga."
        )

        save_message(
            session_id,
            "assistant",
            reply
        )

        return jsonify({"reply": reply})


# =========================================================
# STARTUP
# =========================================================

try:

    init_db()
    migrate_legacy_memories()

except Exception as error:

    print("Database startup warning:", error)


if __name__ == "__main__":

    port = int(os.environ.get("PORT", 5000))

    app.run(
        host="0.0.0.0",
        port=port
    )
