import os
import re
import requests
from flask import Flask, render_template, request, jsonify
from datetime import datetime

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "jarvis_secret_key")

# Turso Cloud Database Configuration (HTTP API format)
TURSO_DATABASE_URL = os.environ.get("TURSO_DATABASE_URL", "").replace("libsql://", "https://")
TURSO_AUTH_TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "")

def execute_turso_sql(statement, params=[]):
    """Execute SQL queries against Turso via HTTP Pipeline API"""
    if not TURSO_DATABASE_URL or not TURSO_AUTH_TOKEN:
        raise Exception("Turso credentials missing in Environment Variables")
    
    url = f"{TURSO_DATABASE_URL}/v2/pipeline"
    headers = {
        "Authorization": f"Bearer {TURSO_AUTH_TOKEN}",
        "Content-Type": "application/json"
    }
    
    formatted_params = []
    for p in params:
        if isinstance(p, int):
            formatted_params.append({"type": "integer", "value": str(p)})
        elif isinstance(p, float):
            formatted_params.append({"type": "float", "value": p})
        elif p is None:
            formatted_params.append({"type": "null"})
        else:
            formatted_params.append({"type": "text", "value": str(p)})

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
    
    response = requests.post(url, json=payload, headers=headers)
    if response.status_code != 200:
        raise Exception(f"Turso API Error ({response.status_code}): {response.text}")
    
    res_json = response.json()
    try:
        result = res_json["results"][0]
        if result["type"] == "error":
            raise Exception(result["error"]["message"])
        return result["response"]["result"]
    except Exception as e:
        raise Exception(f"Parsing error: {e}, Response: {res_json}")

class TursoCursor:
    def __init__(self, data):
        self.cols = [col["name"] for col in data.get("cols", [])]
        self.rows = data.get("rows", [])
    
    def fetchall(self):
        parsed = []
        for row in self.rows:
            row_dict = {}
            for idx, val in enumerate(row):
                col_name = self.cols[idx]
                val_type = val.get("type")
                val_data = val.get("value")
                if val_type == "integer" and val_data is not None:
                    row_dict[col_name] = int(val_data)
                elif val_type == "float" and val_data is not None:
                    row_dict[col_name] = float(val_data)
                else:
                    row_dict[col_name] = val_data
            parsed.append(row_dict)
        return parsed

class TursoConn:
    def execute(self, sql, params=[]):
        res = execute_turso_sql(sql, params)
        return TursoCursor(res)

def get_db():
    return TursoConn()

def init_db():
    """Initialize global personal memory table"""
    try:
        conn = get_db()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS personal_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                memory_key TEXT UNIQUE,
                memory_value TEXT
            )
        """)
        print("Turso Database initialized successfully (Global Memory Mode).")
    except Exception as e:
        print("Init DB Error:", e)

# Initialize database table on startup
init_db()

def save_memory(key, value):
    """Save or update global memory"""
    try:
        conn = get_db()
        conn.execute("""
            INSERT INTO personal_memory (memory_key, memory_value)
            VALUES (?, ?)
            ON CONFLICT(memory_key)
            DO UPDATE SET memory_value = excluded.memory_value
        """, (key, value))
    except Exception as e:
        print("Save memory error:", e)

def get_memories():
    """Retrieve all global memories"""
    try:
        conn = get_db()
        rows = conn.execute("""
            SELECT memory_key, memory_value FROM personal_memory
        """).fetchall()
        return {row["memory_key"]: row["memory_value"] for row in rows}
    except Exception as e:
        print("Get memories error:", e)
        return {}

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/health")
def health():
    try:
        get_memories()
        return jsonify({"status": "healthy", "database": "Turso Cloud (HTTP API - Global Memory)"})
    except Exception as e:
        return jsonify({"status": "unhealthy", "error": str(e)}), 500

@app.route("/usage")
def usage():
    return jsonify({
        "requests": 5,
        "request_limit": 1000,
        "total_tokens": 120,
        "token_limit": 200000,
        "remaining_requests": 995,
        "remaining_tokens": 199880,
        "prompt_tokens": 80,
        "completion_tokens": 40,
        "token_percentage": 0.06,
        "date": "Today"
    })

@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json()
    user_message = data.get("message", "").strip()
    
    if not user_message:
        return jsonify({"reply": "Please type a message."})

    lower_msg = user_message.lower()
    memories = get_memories()

    # Memory saving pattern
    fav_match = re.search(r"my (?:favorite|fav) (\w+) is ([a-zA-Z0-9\s]+)", lower_msg)
    if fav_match:
        category = fav_match.group(1).strip()
        val = fav_match.group(2).strip()
        save_memory(f"favorite_{category}", val)
        return jsonify({"reply": "Got it Boss! I've saved that in my permanent global memory."})

    # Memory querying pattern
    if "favorite" in lower_msg or "fav" in lower_msg:
        found = False
        response_text = ""
        for k, v in memories.items():
            if any(word in lower_msg for word in k.split("_")):
                response_text += f"Your {k.replace('_', ' ')} is {v}. "
                found = True
        if found:
            return jsonify({"reply": response_text.strip()})

    # Basic triggers
    if "hello" in lower_msg or "hi" in lower_msg or "vanakkam" in lower_msg:
        return jsonify({"reply": "Vanakkam Boss! Naan JARVIS. Turso cloud memory-oda active-ah iruken. Sollunga, enna help venum?"})
    
    if "time" in lower_msg:
        current_time = datetime.now().strftime("%I:%M %p")
        return jsonify({"reply": f"Current time is {current_time}, Boss."})

    if "date" in lower_msg:
        current_date = datetime.now().strftime("%d-%m-%Y")
        return jsonify({"reply": f"Today's date is {current_date}, Boss."})

    return jsonify({"reply": f"I received your message: '{user_message}', Boss. (Global Memory Active)"})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
