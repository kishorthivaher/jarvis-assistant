"""JARVIS speech-to-text service foundation."""


class JarvisSpeechToText:

    def __init__(self, language="ta-IN"):
        self.language = language

    def get_status(self):
        return {
            "ready": False,
            "language": self.language,
            "message": "Speech recognition provider is not connected."
        }
