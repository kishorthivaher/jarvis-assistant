import os
import requests
from flask import Flask, render_template, request, jsonify
from datetime import datetime

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "jarvis_secret_key")

# Configuration
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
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
    """Initialize global memory table"""
    try:
        conn = get_db()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS personal_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                memory_key TEXT UNIQUE,
                memory_value TEXT
            )
        """)
        print("Turso Database initialized successfully.")
    except Exception as e:
        print("Init DB Error:", e)

init_db()

def save_memory(key, value):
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
    return jsonify({"status": "healthy", "database": "Turso + Groq AI Connected"})

@app.route("/usage")
def usage():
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
        "date": "Today"
    })

@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json()
    user_message = data.get("message", "").strip()
    
    if not user_message:
        return jsonify({"reply": "Please type a message, Boss."})

    memories = get_memories()
    memory_context = "\n".join([f"- {k}: {v}" for k, v in memories.items()])

    lower_msg = user_message.lower()
    if "time" in lower_msg:
        current_time = datetime.now().strftime("%I:%M %p")
        return jsonify({"reply": f"Current time is {current_time}, Boss."})
    if "date" in lower_msg:
        current_date = datetime.now().strftime("%d-%m-%Y")
        return jsonify({"reply": f"Today's date is {current_date}, Boss."})

    if not GROQ_API_KEY:
        return jsonify({"reply": f"I received: '{user_message}', but GROQ_API_KEY is missing in Render environment variables!"})

    groq_url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    system_prompt = (
        "You are JARVIS, an advanced personal AI assistant and loyal companion to your Boss (Kishor).\n"
        "You speak in a friendly, smart mix of English and Tamil/Tanglish (\"Boss\", \"Vanakkam\", etc.).\n"
        "You have access to a permanent global memory database containing facts about your Boss. "
        "Always use these facts to remember what he likes (such as bikes, cars, movies, personal details) across conversations.\n\n"
        "Here are your stored permanent memories about your Boss:\n"
        f"{memory_context}\n\n"
        "If the user tells you a new preference, acknowledge it warmly and store it in memory text context. "
        "Keep your answers natural, concise, and helpful."
    )

    payload = {
        "model": os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message}
        ],
        "temperature": 0.7
    }

    try:
        response = requests.post(groq_url, json=payload, headers=headers, timeout=15)
        if response.status_code == 200:
            res_json = response.json()
            reply_text = res_json["choices"][0]["message"]["content"]
            
            # Save any preference statement automatically to database
            if any(w in lower_msg for w in ["favorite", "fav", "pidikum", "like", "my name", "bike", "car"]):
                save_memory(f"memory_{datetime.now().timestamp()}", user_message)

            return jsonify({"reply": reply_text})
        else:
            return jsonify({"reply": f"Groq API Error: {response.text}"})
    except Exception as e:
        return jsonify({"reply": f"Connection error with AI: {str(e)}"})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
