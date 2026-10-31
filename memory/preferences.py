"""JARVIS user preferences foundation."""


class JarvisPreferences:

    def __init__(self, memory_manager=None):
        self.memory_manager = memory_manager

    def get_status(self):
        return {
            "ready": False,
            "memory_connected": self.memory_manager is not None
        }
