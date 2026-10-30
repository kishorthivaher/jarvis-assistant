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
