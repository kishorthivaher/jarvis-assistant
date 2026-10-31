"""JARVIS memory search engine."""


class JarvisMemorySearch:
    """Search saved JARVIS memories."""

    def __init__(self, memory_manager):
        self.memory_manager = memory_manager

    def search(self, query, limit=10):
        if not isinstance(query, str) or not query.strip():
            return []

        query_words = set(query.lower().split())

        if not query_words:
            return []

        memories = self.memory_manager.get_memories()
        results = []

        for key, value in memories.items():
            if value is None:
                continue

            text = f"{key} {value}".lower()
            score = sum(
                1 for word in query_words
                if word in text
            )

            if score > 0:
                results.append({
                    "key": key,
                    "value": value,
                    "score": score
                })

        results.sort(
            key=lambda item: item["score"],
            reverse=True
        )

        return results[:max(1, min(int(limit), 50))]
