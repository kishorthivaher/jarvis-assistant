"""JARVIS AI brain.

Handles AI provider communication and response generation.
"""


class JarvisBrain:
    def __init__(self):
        self.provider = "groq"

    def get_status(self):
        return {
            "provider": self.provider,
            "ready": False,
            "message": "AI engine is not connected yet."
        }
