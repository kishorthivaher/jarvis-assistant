
# ---------------- GROQ AI ----------------

def ask_gemini(history, memories):

    api_key = os.environ.get("GROQ_API_KEY")

    if not api_key:
        return "GROQ_API_KEY missing. Render Environment check pannunga."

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
- Never claim something was saved unless it is present in memory.
- If the user changes a preference, use the latest value.
- Do not invent personal details.
- Call the user Kishor or use a natural friendly form of address.
"""

    messages = [
        {
            "role": "system",
            "content": system_prompt
        }
    ]

    for item in history:
        role = item["role"]

        if role == "model":
            role = "assistant"

        messages.append({
            "role": role,
            "content": item["parts"][0]["text"]
        })

    data = {
        "model": "openai/gpt-oss-20b",
        "messages": messages
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key
        },
        method="POST"
    )

    try:

        with urllib.request.urlopen(req, timeout=60) as response:

            result = json.loads(
                response.read().decode("utf-8")
            )

        return result["choices"][0]["message"]["content"]

    except urllib.error.HTTPError as error:

        error_body = error.read().decode(
            "utf-8",
            errors="replace"
        )

        print("Groq HTTP error:", error.code, error_body)

        return "Groq API error. Render Logs check pannunga."

    except Exception as error:

        print("Groq error:", str(error))

        return "Groq connect aagala. Konjam neram kazhichu try pannunga."
