"""JARVIS security audit foundation."""


class JarvisAudit:

    def record(self, action, status):
        return {
            "action": action,
            "status": status,
            "recorded": False
        }
