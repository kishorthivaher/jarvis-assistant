"""JARVIS main orchestration module."""


class JarvisOrchestrator:

    def __init__(self, brain, planner, intent):
        self.brain = brain
        self.planner = planner
        self.intent = intent

    def get_status(self):
        return {
            "ready": False,
            "modules": {
                "brain": self.brain is not None,
                "planner": self.planner is not None,
                "intent": self.intent is not None
            }
        }
