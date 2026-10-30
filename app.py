import os
import re
import json
import ast
import operator
import secrets
import urllib.request
import urllib.error

from datetime import datetime
from zoneinfo import ZoneInfo

from flask import (
    Flask,
    render_template,
    request,
    jsonify,
    session,
    g,
    has_request_context
)


# =====================================================
# FLASK CONFIGURATION
# =====================================================

app = Flask(__name__)

app.secret_key = os.environ.get(
    "FLASK_SECRET_KEY",
    "temporary-local-key-change-this"
)

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

TURSO_DATABASE_URL = os.environ.get("TURSO_DATABASE_URL", "")
TURSO_AUTH_TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "")

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")

GROQ_MODEL = os.environ.get(
    "GROQ_MODEL",
    "llama-3.3-70b-versatile"
)

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

DAILY_TOKEN_LIMIT = int(
    os.environ.get("GROQ_DAILY_TOKEN_LIMIT", "200000")
)

DAILY_REQUEST_LIMIT = int(
    os.environ.get("GROQ_DAILY_REQUEST_LIMIT", "1000")
)

TIMEZONE = ZoneInfo("Asia/Kolkata")


# =====================================================
# TIME
# =====================================================

def current_time():
    return datetime.now(TIMEZONE)


def today_string():
    return current_time().strftime("%Y-%m-%d")


# =====================================================
# TURSO HTTP API DATABASE CLIENT
# =====================================================

def execute_turso_sql(sql, params=()):
    if not TURSO_DATABASE_URL or not TURSO_AUTH_TOKEN:
        raise RuntimeError("TURSO_DATABASE_URL or TURSO_AUTH_TOKEN is missing.")

    # Convert libsql:// to https://
    url = TURSO_DATABASE_URL.strip()
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    url = url.rstrip("/") + "/v2/pipeline"

    statements = []
    # Add main statement
    stmt = {"sql": sql}
    if params:
        args = []
        for p in params:
            if isinstance(p, int):
                args.append({"type": "integer", "value": str(p)})
            elif isinstance(p, float):
                args.append({"type": "float", "value": str(p)})
            elif p is None:
                args.append({"type": "null"})
            else:
                args.append({"type": "text", "value": str(p)})
        stmt["args"] = args
    statements.append(stmt)

    payload = {"requests": [{"type": "execute", "stmt": stmt} for stmt in statements]}
    data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": "Bearer " + TURSO_AUTH_TOKEN,
            "Content-Type": "application/json"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            res_data = json.loads(response.read().decode("utf-8"))
            
        # Parse Turso pipeline response format
        result_sets = []
        results = res_data.get("results", [])
        for r in results:
            if r.get("type") == "ok":
                resp = r.get("response", {}).get("result", {})
                cols = [c["name"] for c in resp.get("cols", [])]
                rows = []
                for row_raw in resp.get("rows", []):
                    row_dict = {}
                    for i, val_obj in enumerate(row_raw):
                        val = None
                        if val_obj.get("type") == "text":
                            val = val_obj.get("value")
                        elif val_obj.get("type") == "integer":
                            val = int(val_obj.get("value", 0))
                        elif val_obj.get("type") == "float":
                            val = float(val_obj.get("value", 0.0))
                        elif val_obj.get("type") == "null":
                            val = None
                        else:
                            val = val_obj.get("value")
                        row_dict[cols[i]] = val
                    rows.append(row_dict)
                result_sets.append(rows)
            elif r.get("type") == "error":
                print("Turso Execution Error:", r.get("error"))
                result_sets.append([])
        return result_sets[0] if result_sets else []
    except Exception as e:
        print("Turso HTTP Request Error:", e)
        return []


class TursoDBWrapper:
    def __init__(self):
        pass

    def execute(self, sql, parameters=()):
        # Normalize positional arguments if passed as tuple/list
        rows = execute_turso_sql(sql, parameters)
        return TursoCursor(rows)

    def commit(self):
        pass

    def close(self):
        pass


class TursoCursor:
    def __init__(self, rows):
        self.rows = rows
        self.index = 0

    def fetchone(self):
        if self.index < len(self.rows):
            row = self.rows[self.index]
            self.index += 1
            return row
        return None

    def fetchall(self):
        res = self.rows[self.index:]
        self.index = len(self.rows)
        return res


def get_db():
    return TursoDBWrapper()


@app.teardown_appcontext
def close_request_database(error=None):
    pass


# =====================================================
# DATABASE INITIALIZATION
# =====================================================

def init_db():
    try:
        # Create tables using standard Turso HTTP requests
        execute_turso_sql("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        execute_turso_sql("""
            CREATE TABLE IF NOT EXISTS personal_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                memory_key TEXT NOT NULL,
                memory_value TEXT NOT NULL,
                UNIQUE(session_id, memory_key)
            )
        """)

        execute_turso_sql("""
            CREATE TABLE IF NOT EXISTS api_usage (
                usage_date TEXT PRIMARY KEY,
                requests INTEGER DEFAULT 0,
                prompt_tokens INTEGER DEFAULT 0,
                completion_tokens INTEGER DEFAULT 0,
                total_tokens INTEGER DEFAULT 0
            )
        """)
        print("Turso HTTP database initialized successfully.")
    except Exception as e:
        print("Database initialization error:", e)


# =====================================================
# USER SESSION
# =====================================================

def get_session_id():
    if "jarvis_session_id" not in session:
        session["jarvis_session_id"] = secrets.token_hex(16)
    return session["jarvis_session_id"]


# =====================================================
# SAVE CONVERSATION
# =====================================================

def save_message(role, content):
    try:
        conn = get_db()
        session_id = get_session_id()

        conn.execute("""
            INSERT INTO conversations
            (session_id, role, content, created_at)
            VALUES (?, ?, ?, ?)
        """, (
            session_id,
            role,
            content,
            current_time().isoformat()
        ))
    except Exception as e:
        print("Save message error:", e)


# =====================================================
# GET CONVERSATION HISTORY
# =====================================================

def get_history():
    try:
        conn = get_db()
        rows = conn.execute("""
            SELECT role, content
            FROM conversations
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT 20
        """, (get_session_id(),)).fetchall()

        return list(reversed(rows))
    except Exception as e:
        print("Get history error:", e)
        return []


# =====================================================
# PERSONAL MEMORY
# =====================================================

def save_memory(key, value):
    try:
        conn = get_db()
        conn.execute("""
            INSERT INTO personal_memory
            (session_id, memory_key, memory_value)
            VALUES (?, ?, ?)
            ON CONFLICT(session_id, memory_key)
            DO UPDATE SET memory_value = excluded.memory_value
        """, (
            get_session_id(),
            key,
            value
        ))
    except Exception as e:
        print("Save memory error:", e)


def get_memories():
    try:
        conn = get_db()
        rows = conn.execute("""
            SELECT memory_key, memory_value
            FROM personal_memory
            WHERE session_id = ?
        """, (get_session_id(),)).fetchall()

        return {
            row["memory_key"]: row["memory_value"]
            for row in rows
        }
    except Exception as e:
        print("Get memories error:", e)
        return {}


def format_memories():
    memories = get_memories()
    if not memories:
        return "No personal memories saved."

    result = []
    for key, value in memories.items():
        readable_key = key.replace("_", " ").title()
        result.append(f"{readable_key}: {value}")
    return "\n".join(result)


def extract_memory(message):
    text = message.strip()
    patterns = [
        (r"my favorite color is (.+)", "favorite_color"),
        (r"my favourite color is (.+)", "favorite_color"),
        (r"my favourite colour is (.+)", "favorite_color"),
        (r"my favorite colour is (.+)", "favorite_color")
    ]

    for pattern, key in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            value = match.group(1).strip()
            if value:
                save_memory(key, value)


# =====================================================
# SAFE CALCULATOR
# =====================================================

OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos
}


def evaluate_expression(node):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError("Invalid number")

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in OPERATORS:
            raise ValueError("Unsupported operator")

        left = evaluate_expression(node.left)
        right = evaluate_expression(node.right)

        if op_type is ast.Pow and abs(right) > 10:
            raise ValueError("Power too large")

        result = OPERATORS[op_type](left, right)
        if abs(result) > 10**15:
            raise ValueError("Result too large")
        return result

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in OPERATORS:
            raise ValueError("Unsupported operator")
        return OPERATORS[op_type](
            evaluate_expression(node.operand)
        )

    raise ValueError("Invalid calculation")


def safe_calculate(expression):
    expression = expression.strip()
    expression = expression.replace(",", "")
    if not re.fullmatch(r"[0-9+\-*/().% ]+", expression):
        raise ValueError("Invalid calculation")

    tree = ast.parse(expression, mode="eval")
    return evaluate_expression(tree.body)


# =====================================================
# LOCAL COMMANDS
# =====================================================

def local_command(message):
    text = message.strip().lower()
    now = current_time()

    greetings = ["hi", "hello", "hey", "vanakkam", "hai"]

    if text in greetings:
        return "Vanakkam Boss! Sollunga, enna help venum?"

    if any(word in text for word in ["who are you", "your name", "nee yar", "un name", "who r u"]):
        return "Naan JARVIS, unga personal AI assistant Boss."

    if text in ["time", "what is the time", "current time", "time now"] or ("time" in text and len(text) < 35):
        return "Ippo time " + now.strftime("%I:%M %p") + " Boss."

    if text in ["date", "today date", "today date enna", "what is today's date"]:
        return "Innaiku date " + now.strftime("%d-%m-%Y") + " Boss."

    if text in ["help", "what can you do", "help me"]:
        return (
            "Naan questions answer pannuvaen, "
            "calculations seiven, time and date solluvaen, "
            "ungaloda conversation-ai remember pannuvaen Boss."
        )

    calculation_match = re.search(r"(?:calculate|what is|solve)\s+(.+)", text)
    if calculation_match:
        expression = calculation_match.group(1)
        try:
            result = safe_calculate(expression)
            return f"Answer: {result}"
        except Exception:
            return "Boss, calculation puriyala. Marubadiyum try pannunga."

    if text in ["open youtube", "youtube open"]:
        return "Website: https://www.youtube.com"

    if text in ["open google", "google open"]:
        return "Website: https://www.google.com"

    return None


# =====================================================
# API USAGE TRACKING
# =====================================================

def get_usage():
    date = today_string()
    requests = 0
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0

    try:
        conn = get_db()
        row = conn.execute("""
            SELECT requests, prompt_tokens,
                   completion_tokens, total_tokens
            FROM api_usage
            WHERE usage_date = ?
        """, (date,)).fetchone()

        if row:
            requests = int(row.get("requests", 0) or 0)
            prompt_tokens = int(row.get("prompt_tokens", 0) or 0)
            completion_tokens = int(row.get("completion_tokens", 0) or 0)
            total_tokens = int(row.get("total_tokens", 0) or 0)
    except Exception as e:
        print("Get usage error:", e)

    remaining_requests = max(0, DAILY_REQUEST_LIMIT - requests)
    remaining_tokens = max(0, DAILY_TOKEN_LIMIT - total_tokens)
    percentage = 0

    if DAILY_TOKEN_LIMIT > 0:
        percentage = (total_tokens / DAILY_TOKEN_LIMIT) * 100

    return {
        "date": date,
        "requests": requests,
        "request_limit": DAILY_REQUEST_LIMIT,
        "remaining_requests": remaining_requests,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "token_limit": DAILY_TOKEN_LIMIT,
        "remaining_tokens": remaining_tokens,
        "token_percentage": percentage
    }


def record_usage(usage):
    if not usage:
        return

    prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
    completion_tokens = int(usage.get("completion_tokens", 0) or 0)
    total_tokens = int(usage.get("total_tokens", prompt_tokens + completion_tokens) or 0)

    try:
        conn = get_db()
        conn.execute("""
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
    except Exception as e:
        print("Record usage error:", e)


# =====================================================
# GROQ SYSTEM PROMPT
# =====================================================

def get_system_prompt():
    memories = format_memories()
    return f"""
You are JARVIS, a personal AI assistant.
You are speaking directly with your user, Boss.

PERSONALITY:
- Speak naturally like a friendly human.
- Be warm, calm, intelligent and confident.
- Do not sound like a robot or textbook.
- Keep conversations relaxed and natural.

LANGUAGE:
- If the user speaks Tamil, reply in Tamil.
- If the user speaks Tanglish, reply in Tanglish.
- If the user speaks English, reply in English.
- Understand Tamil written using English letters.
- Do not unnecessarily switch languages.

RESPONSE STYLE:
- Prefer short, direct answers.
- Normally answer in 1 to 4 sentences.
- Do not give long explanations unless the user asks.
- Do not repeat the user's question.
- Avoid unnecessary headings and bullet points in casual conversation.
- Ask only one question when clarification is needed.
- Do not repeat the same information.
- For simple questions, give simple answers.
- For technical help, explain step by step.
- When the user asks for complete code, provide complete code.
- Give detailed answers only when requested.

VOICE-FRIENDLY STYLE:
- Write responses that sound natural when spoken aloud.
- Avoid unnecessary symbols, markdown formatting and long lists.
- Use conversational sentences.
- Do not include stage directions such as *laughs* or *speaking*.
- Do not read out URLs unnecessarily.

ADDRESS:
- The user prefers to be addressed as Boss.
- Use Boss naturally when appropriate.
- Do not add Boss to every sentence.

ACCURACY:
- Never invent facts.
- If you do not know something, say so clearly.
- Never claim that you performed an action unless it actually happened.

USER MEMORY:
{memories}
"""


# =====================================================
# GROQ AI REQUEST
# =====================================================

def ask_groq(message):
    if not GROQ_API_KEY:
        return {
            "success": False,
            "reply": "Boss, Groq API key configure pannala."
        }

    usage = get_usage()
    if usage["remaining_requests"] <= 0:
        return {
            "success": False,
            "reply": "Boss, today's request limit mudinjiduchu. Naalaikku try pannunga."
        }

    if usage["remaining_tokens"] <= 0:
        return {
            "success": False,
            "reply": "Boss, today's token limit mudinjiduchu. Naalaikku try pannunga."
        }

    history = get_history()
    messages = [{"role": "system", "content": get_system_prompt()}]

    for item in history:
        if item["role"] in ["user", "assistant"]:
            messages.append({"role": item["role"], "content": item["content"]})

    messages.append({"role": "user", "content": message})

    payload = {
        "model": GROQ_MODEL,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 500,
        "stream": False
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        GROQ_API_URL,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + GROQ_API_KEY,
            "User-Agent": "JarvisAssistant/1.0",
            "Accept": "application/json"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))

        reply = result["choices"][0]["message"]["content"]
        api_usage = result.get("usage", {})
        record_usage(api_usage)

        return {
            "success": True,
            "reply": reply.strip(),
            "usage": get_usage()
        }
    except urllib.error.HTTPError as error:
        error_body = error.read().decode("utf-8", errors="replace")
        print("Groq HTTP Error:", error.code, error_body)
        return {
            "success": False,
            "reply": "Boss, AI server-la oru problem. Konjam neram kazhichu try pannunga."
        }
    except urllib.error.URLError as error:
        print("Groq Connection Error:", error)
        return {
            "success": False,
            "reply": "Boss, internet connection problem. Marubadiyum try pannunga."
        }
    except Exception as error:
        print("Groq Error:", error)
        return {
            "success": False,
            "reply": "Boss, response generate panna mudiyala. Marubadiyum try pannunga."
        }


# =====================================================
# HOME PAGE
# =====================================================

@app.route("/")
def home():
    get_session_id()
    return render_template("index.html")


# =====================================================
# USAGE API
# =====================================================

@app.route("/usage", methods=["GET"])
def usage_route():
    try:
        usage = get_usage()
        return jsonify(usage), 200
    except Exception as error:
        print("USAGE API ERROR:", repr(error))
        return jsonify({
            "success": False,
            "error": "Usage database error"
        }), 500


# =====================================================
# CHAT API
# =====================================================

@app.route("/chat", methods=["POST"])
def chat():
    get_session_id()
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()

    if not message:
        return jsonify({"reply": "Boss, message empty-a irukku."}), 400

    if len(message) > 10000:
        return jsonify({"reply": "Boss, message romba perusa irukku. Konjam short-a anuppunga."}), 400

    save_message("user", message)
    extract_memory(message)

    local_reply = local_command(message)
    if local_reply:
        save_message("assistant", local_reply)
        return jsonify({
            "reply": local_reply,
            "usage": get_usage()
        })

    result = ask_groq(message)
    reply = result["reply"]

    if result["success"]:
        save_message("assistant", reply)

    usage_data = result.get("usage")
    if usage_data is None:
        usage_data = get_usage()

    return jsonify({
        "reply": reply,
        "usage": usage_data
    })


# =====================================================
# HEALTH CHECK
# =====================================================

@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "online",
        "assistant": "JARVIS",
        "provider": "Groq",
        "model": GROQ_MODEL,
        "api_configured": bool(GROQ_API_KEY),
        "database": "Turso Cloud (HTTP API)",
        "time": current_time().isoformat()
    })


# =====================================================
# START APPLICATION
# =====================================================

init_db()


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )
