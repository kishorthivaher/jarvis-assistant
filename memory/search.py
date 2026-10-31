"""JARVIS memory search foundation."""


class JarvisMemorySearch:

    def __init__(self, database=None):
        self.database = database

    def search(self, query):
        if not isinstance(query, str) or not query.strip():
            return []

        return []
