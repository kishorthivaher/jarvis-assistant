"""JARVIS conversation history foundation."""


class JarvisConversationHistory:

    def __init__(self, database=None):
        self.database = database

    def get_status(self):
        return {
            "ready": False,
            "database_connected": self.database is not None
        }
