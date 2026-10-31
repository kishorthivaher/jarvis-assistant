"""JARVIS authentication module foundation."""


class JarvisAuth:

    def get_status(self):
        return {
            "ready": False,
            "message": "Authentication module is not connected yet."
        }
