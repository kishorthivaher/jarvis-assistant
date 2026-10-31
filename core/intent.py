"""JARVIS intent detection foundation."""


class JarvisIntent:
    def detect(self, message):
        if not isinstance(message, str) or not message.strip():
            return {
                "intent": "unknown",
                "confidence": 0.0
            }

        return {
            "intent": "general_chat",
            "confidence": 0.5
        }
