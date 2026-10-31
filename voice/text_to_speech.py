"""JARVIS text-to-speech service foundation."""


class JarvisTextToSpeech:

    def __init__(self, language="ta-IN"):
        self.language = language

    def get_status(self):
        return {
            "ready": False,
            "language": self.language,
            "message": "Speech synthesis provider is not connected."
        }
