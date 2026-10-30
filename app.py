import os
import re
import requests
from datetime import datetime
from flask import Flask, render_template, request, jsonify

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key")

# ---------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b").strip()
TURSO_DATABASE_URL = os.environ.get("TURSO_DATABASE_URL", "").strip()
TURSO_DATABASE_URL = TURSO_DATABASE_URL.replace("libsql://", "https://").rstrip("/")
TURSO_AUTH_TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "").strip()

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"

# Stable keys make preferences available to every device using this Turso DB.
PREFERENCE_ALIASES = {
    "bike": ("bike", "bikes", "motorbike", "motorcycle"),
    "colour": ("colour", "color"),
    "car": ("car", "cars"),
    "movie": ("movie", "movies", "film"),
    "food": ("food", "dish"),
    "phone": ("phone", "mobile"),
    "game": ("game", "games"),
    "sport": ("sport", "sports"),
    "actor": ("actor", "actress"),
    "team": ("team", "club"),
}


# ---------------------------------------------------------------------
# Turso HTTP Pipeline helpers
# ---------------------------------------------------------------------
def execute_turso_sql(statement, params=None):
    if not TURSO_DATABASE_URL or not TURSO_AUTH_TOKEN:
        raise RuntimeError("Turso credentials are missing in Render Environment Variables.")

    params = params or []
    args = []
    for value in params:
        if isinstance(value, bool):
            args.append({"type": "integer", "value": "1" if value else "0"})
        elif isinstance(value, int):
            args.append({"type": "integer", "value": str(value)})
        elif isinstance(value, float):
            args.append({"type": "float", "value": value})
        elif value is None:
            args.append({"type": "null"})
        else:
            args.append({"type": "text", "value": str(value)})

    payload = {
        "requests": [
            {"type": "execute", "stmt": {"sql": statement, "args": args}},
            {"type": "close"},
        ]
    }
    headers = {
        "Authorization": f"Bearer {TURSO_AUTH_TOKEN}",
        "Content-Type": "application/json",
    }
    response = requests.post(
        f"{TURSO_DATABASE_URL}/v2/pipeline",
        json=payload,
        headers=headers,
        timeout=20,
    )
    response.raise_for_status()

    body = response.json()
    first = body.get("results", [{}])[0]
    if first.get("type") == "error":
        raise RuntimeError(first.get("error", {}).get("message", "Turso SQL error"))
    return first.get("response", {}).get("result", {})


class TursoCursor:
    def __init__(self, result):
        self.columns = [column["name"] for column in result.get("cols", [])]
        self.rows = result.get("rows", [])

    def fetchall(self):
        output = []
        for row in self.rows:
            item = {}
            for index, cell in enumerate(row):
                if index >= len(self.columns):
                    continue
                value = cell.get("value")
                if cell.get("type") == "integer" and value is not None:
                    value = int(value)
                elif cell.get("type") == "float" and value is not None:
                    value = float(value)
                item[self.columns[index]] = value
            output.append(item)
        return output


class TursoConnection:
    def execute(self, sql, params=None):
        return TursoCursor(execute_turso_sql(sql, params))


def get_db():
    return TursoConnection()


def init_db():
    try:
        get_db().execute("""
            CREATE TABLE IF NOT EXISTS personal_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL DEFAULT 'shared',
                memory_key TEXT NOT NULL,
                memory_value TEXT,
                UNIQUE(session_id, memory_key)
            )
        """)
        print("Turso shared memory table is ready.")
    except Exception as exc:
        print("Turso initialization error:", exc)


SHARED_MEMORY_SESSION_ID = "shared"

def save_memory(key, value):
    try:
        get_db().execute("""
            INSERT INTO personal_memory (session_id, memory_key, memory_value)
            VALUES (?, ?, ?)
            ON CONFLICT(session_id, memory_key)
            DO UPDATE SET memory_value = excluded.memory_value
        """, (SHARED_MEMORY_SESSION_ID, key, value))
        return True
    except Exception as exc:
        print("Save memory error:", exc)
        return False


def get_memories():
    try:
        rows = get_db().execute("""
            SELECT session_id, memory_key, memory_value
            FROM personal_memory
            WHERE memory_key IS NOT NULL
            ORDER BY
                CASE WHEN session_id = 'shared' THEN 1 ELSE 0 END ASC,
                id ASC
        """).fetchall()

        memories = {}
        for row in rows:
            key = row.get("memory_key")
            value = row.get("memory_value")
            if key and value is not None:
                memories[key] = value
        return memories
    except Exception as exc:
        print("Get memories error:", exc)
        return {}


# ---------------------------------------------------------------------
# Preference extraction and retrieval
# ---------------------------------------------------------------------
def extract_preference(message):
    """Extract explicit statements such as 'My favourite bike is Yamaha R15'."""
    text = message.strip()

    for category, aliases in PREFERENCE_ALIASES.items():
        alias_group = "|".join(re.escape(alias) for alias in aliases)
        patterns = (
            rf"\bmy\s+(?:favourite|favorite|fav)\s+(?:{alias_group})\s+(?:is|=|:)\s*(.+)",
            rf"\bmy\s+(?:{alias_group})\s+(?:is|=|:)\s*(.+)",
            rf"\b(?:enoda|ennoda)\s+(?:{alias_group})\s+(?:is|=|:)\s*(.+)",
        )
        for pattern in patterns:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                value = match.group(1).strip().strip(" .,!؟?")
                if value and len(value) <= 150:
                    return f"favorite_{category}", value
    return None


def preference_key_for_question(message):
    text = message.lower()
    question_markers = (
        "my favourite", "my favorite", "my fav", "what is my", "what's my",
        "which is my", "what do i like", "what i like", "enoda", "ennoda",
    )
    if not any(marker in text for marker in question_markers):
        return None

    for category, aliases in PREFERENCE_ALIASES.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", text) for alias in aliases):
            return f"favorite_{category}"
    return None


def recover_old_preference(memories, wanted_key):
    """Recover a preference previously stored as a random memory_<timestamp> key."""
    for old_value in memories.values():
        recovered = extract_preference(str(old_value))
        if recovered and recovered[0] == wanted_key:
            save_memory(wanted_key, recovered[1])
            return recovered[1]
    return None


def memory_context(memories):
    lines = []
    for key, value in memories.items():
        if key.startswith("favorite_"):
            label = key.replace("favorite_", "").replace("_", " ")
            lines.append(f"- Boss's {label}: {value}")
        elif key.startswith("memory_"):
            # Keep legacy notes from the earlier app version available to the AI.
            lines.append(f"- Older saved note: {value}")
    return "\n".join(lines[-80:])


init_db()


# ---------------------------------------------------------------------
# Website routes
# ---------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health")
def health():
    db_configured = bool(TURSO_DATABASE_URL and TURSO_AUTH_TOKEN)
    return jsonify({
        "status": "healthy",
        "ai_provider": "Groq",
        "model": GROQ_MODEL,
        "database": "Turso configured" if db_configured else "Turso credentials missing",
    })


@app.route("/usage")
def usage():
    # Retained for compatibility with the existing frontend.
    return jsonify({
        "requests": 10,
        "request_limit": 1000,
        "total_tokens": 250,
        "token_limit": 200000,
        "remaining_requests": 990,
        "remaining_tokens": 199750,
        "prompt_tokens": 150,
        "completion_tokens": 100,
        "token_percentage": 0.12,
        "date": "Today",
    })


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True) or {}
    user_message = str(data.get("message", "")).strip()

    if not user_message:
        return jsonify({"reply": "Please type a message, Boss."})

    lower_message = user_message.lower()

    # Save an explicit preference before asking the AI. A successful reply here
    # means the database write succeeded, not merely that the AI said "noted".
    preference = extract_preference(user_message)
    if preference:
        key, value = preference
        if save_memory(key, value):
            label = key.replace("favorite_", "").replace("_", " ")
            return jsonify({
                "reply": f"Got it, Boss! Your {label} is {value}. I've saved it to our shared memory."
            })
        return jsonify({
            "reply": "Boss, I understood that preference, but I couldn't save it to the shared database. Please check the Turso connection."
        }), 503

    # Local time/date responses.
    if re.search(r"\b(time|neram)\b", lower_message):
        return jsonify({"reply": f"Current time is {datetime.now().strftime('%I:%M %p')}, Boss."})

    if re.search(r"\b(date|today's date|todays date)\b", lower_message):
        return jsonify({"reply": f"Today's date is {datetime.now().strftime('%d-%m-%Y')}, Boss."})

    # Read known preferences directly from Turso so the AI cannot guess them.
    memories = get_memories()
    wanted_key = preference_key_for_question(user_message)
    if wanted_key:
        value = memories.get(wanted_key) or recover_old_preference(memories, wanted_key)
        if value:
            label = wanted_key.replace("favorite_", "favourite ").replace("_", " ")
            return jsonify({"reply": f"Boss, your {label} is {value}."})

    if not GROQ_API_KEY:
        return jsonify({"reply": "GROQ_API_KEY is missing in Render Environment Variables, Boss."}), 503

    system_prompt = (
        "You are JARVIS, Boss's personal AI assistant. Address the user as Boss. "
        "Reply naturally in the language the user uses, including Tamil/Tanglish when appropriate. "
        "Use the saved facts below when relevant. Never invent personal facts and never claim "
        "that you saved something unless the application confirms it. If you do not know a fact, "
        "say so and ask Boss to tell you.\n\n"
        "SAVED SHARED MEMORIES:\n"
        f"{memory_context(memories) or 'No saved memories yet.'}"
    )

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        "temperature": 0.7,
        "max_tokens": 700,
    }

    try:
        response = requests.post(
            GROQ_CHAT_URL, json=payload, headers=headers, timeout=45
        )
        if response.status_code == 200:
            result = response.json()
            reply = result["choices"][0]["message"]["content"]
            return jsonify({"reply": reply or "Sorry Boss, I couldn't form a reply."})

        try:
            error_body = response.json()
            error_message = error_body.get("error", {}).get("message", response.text)
        except ValueError:
            error_message = response.text

        print(f"Groq API error {response.status_code}: {error_message}")
        return jsonify({
            "reply": f"Groq API Error: {error_message}. Please check GROQ_MODEL in Render Environment Variables."
        }), 502

    except requests.Timeout:
        return jsonify({"reply": "The AI service took too long to respond, Boss. Please try again."}), 504
    except requests.RequestException as exc:
        print("Groq connection error:", exc)
        return jsonify({"reply": "I couldn't connect to the AI service, Boss. Please try again."}), 502
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        print("Groq response parsing error:", exc)
        return jsonify({"reply": "The AI service returned an unexpected response, Boss."}), 502


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
