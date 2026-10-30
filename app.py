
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


def ask_openrouter(message):
    api_key = os.environ.get("OPENROUTER_API_KEY")

    if not api_key:
        return "OpenRouter API key set pannala. Render Environment check pannunga."

    model = "google/gemma-4-26b-a4b-it:free"

    url = "https://openrouter.ai/api/v1/chat/completions"

    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are JARVIS, a friendly personal assistant. "
                    "The user's name is Kishor. "
                    "Reply clearly in the language the user uses. "
                    "If the user uses Tamil written in English letters, "
                    "reply in simple Tanglish."
                )
            },
            {
                "role": "user",
                "content": message
            }
        ],
        "temperature": 0.7,
        "max_tokens": 800,
        "stream": False
    }

    data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
            "HTTP-Referer": "https://jarvis-assistant-f5tw.onrender.com",
            "X-Title": "JARVIS Assistant"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))

        choices = result.get("choices", [])

        if choices:
            answer = (
                choices[0]
                .get("message", {})
                .get("content", "")
            )

            if isinstance(answer, str) and answer.strip():
                return answer.strip()

        return "Nanba, Gemma answer varala. Konjam neram kazhichu try pannu."

    except urllib.error.HTTPError as error:
        error_body = error.read().decode("utf-8", errors="replace")
        print("OpenRouter HTTP error:", error.code, error_body)

        if error.code == 401:
            return "OpenRouter API key invalid. Render Environment check pannu."

        if error.code == 402:
            return "OpenRouter request-ku credit/payment thevai padalaam. Paid model-ku switch pannama stop pannirukken."

        if error.code == 429:
            return "OpenRouter free usage limit reached. Konjam neram kazhichu try pannu."

        return "OpenRouter service error. Render logs check pannalam."

    except Exception as error:
        print("OpenRouter connection error:", str(error))
        return "Nanba, OpenRouter connect aagala. Konjam neram kazhichu try pannu."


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

    return jsonify({"reply": ask_openrouter(message)})


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000))
    )
