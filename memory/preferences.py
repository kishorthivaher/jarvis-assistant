"""JARVIS user preference manager."""


class JarvisPreferences:
    """Store and retrieve user preferences."""

    def __init__(self, memory_manager):
        self.memory_manager = memory_manager

    def save_preference(self, name, value):
        if not isinstance(name, str) or not isinstance(value, str):
            return False

        name = name.strip().lower()
        value = value.strip()

        if not name or not value:
            return False

        if len(name) > 100 or len(value) > 2000:
            return False

        return self.memory_manager.save_memory(
            f"preference:{name}",
            value
        )

    def get_preference(self, name, default=None):
        if not isinstance(name, str) or not name.strip():
            return default

        key = f"preference:{name.strip().lower()}"
        memories = self.memory_manager.get_memories()

        return memories.get(key, default)

    def get_all_preferences(self):
        memories = self.memory_manager.get_memories()

        return {
            key.removeprefix("preference:"): value
            for key, value in memories.items()
            if key.startswith("preference:")
        }
