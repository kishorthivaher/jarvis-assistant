import ast
import datetime
import operator
import os
import re
from flask import Flask, render_template, request, jsonify
from openai import OpenAI

app = Flask(__name__)

# Safe calculator: supports numbers and + - * / ** only.
_ALLOWED_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

def safe_calculate(text):
    expression = text.lower().strip()
    for word in ["calculate", "calculator", "jarvis", "what is", "what's"]:
        expression = expression.replace(word, "")
    replacements = {
        "multiplied by": "*", "multiply by": "*", "multiply": "*", "times": "*", "into": "*",
        "divided by": "/", "divide by": "/", "divide": "/", "plus": "+", "add": "+",
        "minus": "-", "subtract": "-",
    }
    for word, symbol in replacements.items():
        expression = expression.replace(word, symbol)
    expression = expression.strip()
    if not expression or not re.fullmatch(r"[0-9.\s()+*/-]+(?:\*\*)?", expression):
        return None
    try:
        tree = ast.parse(expression, mode="eval")
        def evaluate(node):
            if isinstance(node, ast.Expression):
                return evaluate(node.body)
            if isinstance(node, ast.Constant) and type(node.value) in (int, float):
                return node.value
            if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_OPS:
                left, right = evaluate(node.left), evaluate(node.right)
                if isinstance(node.op, ast.Pow) and abs(right) > 10:
                    raise ValueError
                result = _ALLOWED_OPS[type(node.op)](left, right)
                if abs(result) > 1e100:
                    raise ValueError
                return result
            if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_OPS:
                return _ALLOWED_OPS[type(node.op)](evaluate(node.operand))
            raise ValueError
        result = evaluate(tree)
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        return result
    except (ValueError, TypeError, SyntaxError, ZeroDivisionError, OverflowError):
        return None

def answer_local(message):
    text = message.lower().strip()
    now = datetime.datetime.now()
    if any(x in text for x in ["hello", "hi", "hey", "vanakkam", "vanakam"]):
        return "Vanakkam nanba! Naan JARVIS. Enna help venum?"
    if any(x in text for x in ["who are you", "nee yaru", "un peru enna"]):
        return "Naan JARVIS nanba, un personal assistant!"
    if any(x in text for x in ["what is my name", "what's my name", "ennoda name enna", "en name enna"]):
        return "Nanba, un name Kishor!"
    if "time" in text or "neram" in text or "mani" in text:
        return "Nanba, ippo time " + now.strftime("%I:%M %p")
    if "date" in text or "today" in text or "innaiku enna date" in text:
        return "Nanba, inniku date " + now.strftime("%d %B %Y")
    if any(x in text for x in ["help", "commands", "enna panna mudiyum"]):
        return "Nanba, time, date, calculator, hello, website links, and general AI questions try pannalam. Cloud version laptop apps, RAM, battery-ai direct-a control panna mudiyadhu."
    if text.startswith(("calculate ", "calculator ")) or re.search(r"\d\s*(plus|minus|times|multiplied by|divided by|[+*/-])\s*\d", text):
        result = safe_calculate(text)
        if result is not None:
            return f"Nanba, answer {result}"
    websites = {
        "google": "https://www.google.com", "youtube": "https://www.youtube.com",
        "instagram": "https://www.instagram.com", "facebook": "https://www.facebook.com",
        "whatsapp": "https://web.whatsapp.com", "gmail": "https://mail.google.com",
        "github": "https://github.com",
    }
    target = text
    for prefix in ["open website ", "open site ", "open "]:
        if target.startswith(prefix):
            target = target[len(prefix):].strip()
            break
    if target in websites:
        return f"Website: {websites[target]}"
    return None

@app.get("/")
def home():
    return render_template("index.html")

@app.post("/chat")
def chat():
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not message:
        return jsonify({"reply": "Nanba, message type pannu."})
    local = answer_local(message)
    if local is not None:
        return jsonify({"reply": local})

    if not os.getenv("OPENAI_API_KEY"):
        return jsonify({"reply": "Nanba, basic commands work aagum. General AI answers-ku OPENAI_API_KEY and active API billing/quota thevai."})
    try:
        client = OpenAI()
        response = client.responses.create(
            model="gpt-4.1-mini",
            instructions=("You are JARVIS, a helpful personal assistant. Reply clearly. "
                          "The user may speak Tamil written in English letters (Tanglish); reply in Tanglish when appropriate. "
                          "Keep answers concise unless more detail is requested."),
            input=message,
        )
        return jsonify({"reply": response.output_text.strip() or "Sorry nanba, response varala."})
    except Exception as error:
        name = type(error).__name__
        if name == "RateLimitError":
            reply = "Nanba, OpenAI API quota/billing issue irukkalam. API usage and billing check pannu."
        elif name == "AuthenticationError":
            reply = "Nanba, API key invalid-a irukkalam. Render Environment Variables-la check pannu."
        else:
            reply = "Nanba, AI connect aagala. Internet, API access, billing check panni try pannu."
        app.logger.warning("AI request failed: %s", name)
        return jsonify({"reply": reply})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
