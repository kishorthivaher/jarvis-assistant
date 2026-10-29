
import os
import json
import re
import urllib.request
import urllib.error
from datetime import datetime
from flask import Flask, render_template, request, jsonify

app = Flask(__name__)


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


def ask_gemini(message):
    api_key = os.environ.get("GEMINI_API_KEY")

    if not api_key:
        return "Gemini API key set pannala. Render Environment check pannunga."

    # Free-tier model; usage limits apply.
    model = "gemini-3.5-flash"
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + model
        + ":generateContent"
    )

    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "You are JARVIS, a friendly personal assistant. "
                            "The user's name is Kishor. "
                            "Reply clearly in the language the user uses. "
                            "If the user uses Tamil written in English letters, "
                            "reply in simple Tanglish. Question: " + message
                        )
                    }
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": 800
        }
    }

    data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))

        candidates = result.get("candidates", [])
        if candidates:
            parts = candidates[0].get("content", {}).get("parts", [])
            answer = "".join(
                part.get("text", "") for part in parts
            ).strip()

            if answer:
                return answer

        return "Nanba, Gemini answer varala. Konjam vera question try pannu."

    except urllib.error.HTTPError as error:
        if error.code == 429:
            return "Gemini free usage limit reached. Konjam neram kazhichu try pannu."
        if error.code in (400, 403):
            return (
                "Gemini API request failed. API key, model access, "
                "and Google AI Studio settings check pannu."
            )
        return "Gemini service error. Konjam neram kazhichu try pannu."

    except Exception:
        return "Nanba, Gemini connect aagala. Internet and Render logs check pannalam."


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()

    if not message:
        return jsonify({"reply": "Nanba, message type pannu."}), 400

    local_answer = answer_local(message)

    if local_answer is not None:
        return jsonify({"reply": local_answer})

    return jsonify({"reply": ask_gemini(message)})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
