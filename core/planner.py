"""JARVIS task planning module."""


class JarvisPlanner:

    def create_plan(self, task):
        if not task or not isinstance(task, str):
            return {
                "success": False,
                "steps": [],
                "message": "A valid task is required."
            }

        return {
            "success": True,
            "task": task.strip(),
            "steps": [],
            "message": "Task received. Planning engine is under development."
        }
