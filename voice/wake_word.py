"""JARVIS wake-word detection foundation."""


class JarvisWakeWord:

    def __init__(self, keyword="Hey JARVIS"):
        self.keyword = keyword

    def get_status(self):
        return {
            "ready": False,
            "keyword": self.keyword,
            "message": "Wake-word detection provider is not connected."
        }
