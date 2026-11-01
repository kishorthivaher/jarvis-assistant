"""JARVIS AI brain powered by Groq."""

import os
import requests


class JarvisBrain:
    """Connect JARVIS to the Groq chat completion API."""

    API_URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, api_key=None, model=None):
        self.api_key = api_key or os.environ.get("GROQ_API_KEY")
        self.model = model or os.environ.get(
            "GROQ_MODEL",
            "llama-3.3-70b-versatile"
        )

    def is_ready(self):
        return bool(self.api_key)

    def generate(
        self,
        messages,
        system_prompt=None,
        temperature=0.7,
        max_tokens=1000
    ):
        if not self.is_ready():
            raise RuntimeError("Groq API key is not configured.")

        if not isinstance(messages, list) or not messages:
            raise ValueError("A non-empty messages list is required.")

        if system_prompt:
            messages = [
                {"role": "system", "content": system_prompt}
            ] + messages

        for message in messages:
            if (
                not isinstance(message, dict)
                or message.get("role") not in {
                    "system", "user", "assistant"
                }
                or not isinstance(message.get("content"), str)
            ):
                raise ValueError("Invalid chat message format.")

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": max(0, min(float(temperature), 2)),
            "max_tokens": max(1, min(int(max_tokens), 8192))
        }

        response = requests.post(
            self.API_URL,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=45
        )

        response.raise_for_status()
        data = response.json()

        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise RuntimeError("Groq returned an unexpected response.")
