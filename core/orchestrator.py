
"""JARVIS central AI orchestrator."""


class JarvisOrchestrator:
    """Coordinate intent detection, planning and AI responses."""

    def __init__(self, brain, planner, intent):
        self.brain = brain
        self.planner = planner
        self.intent = intent

    def process(self, message, history=None, system_prompt=None):
        if not isinstance(message, str) or not message.strip():
            return {
                "success": False,
                "intent": "general_chat",
                "reply": "Please tell me what you need, Boss.",
                "plan": None
            }

        try:
            detected = self.intent.detect(message)

            if not isinstance(detected, dict):
                detected = {}

            action = detected.get("intent", "general_chat")
            if not isinstance(action, str):
                action = "general_chat"
            allowed_intents = getattr(
                type(self.intent), "ALLOWED_INTENTS", None
            )
            if (
                isinstance(allowed_intents, (set, frozenset))
                and action not in allowed_intents
            ):
                action = "general_chat"

            try:
                confidence = float(detected.get("confidence", 0.0))
            except (TypeError, ValueError):
                confidence = 0.0
            if confidence != confidence or confidence in {
                float("inf"), float("-inf")
            }:
                confidence = 0.0
            confidence = max(0.0, min(confidence, 1.0))

            # Planning creates structured proposed actions. Require a strong
            # classifier signal before returning a plan rather than guessing.
            if action == "task_planning" and confidence < 0.7:
                action = "general_chat"

            if action == "task_planning":
                plan = self.planner.create_plan(message)
                if not isinstance(plan, dict):
                    raise ValueError("Planner returned an invalid result.")

                return {
                    "success": plan.get("success", False),
                    "intent": action,
                    "confidence": confidence,
                    "reply": (
                        "I've prepared a task plan."
                        if plan.get("success")
                        else "I couldn't prepare the task plan."
                    ),
                    "plan": plan
                }

            messages = []

            if isinstance(history, list):
                valid_history = [
                    {
                        "role": item["role"],
                        "content": item["content"]
                    }
                    for item in history
                    if (
                        isinstance(item, dict)
                        and item.get("role") in {"user", "assistant"}
                        and isinstance(item.get("content"), str)
                        and item["content"].strip()
                    )
                ]
                messages.extend(valid_history[-20:])

            messages.append({
                "role": "user",
                "content": message.strip()
            })

            reply = self.brain.generate(
                messages=messages,
                system_prompt=system_prompt
            )
            if not isinstance(reply, str) or not reply.strip():
                raise ValueError("AI brain returned an empty response.")

            return {
                "success": True,
                "intent": action,
                "confidence": confidence,
                "reply": reply,
                "plan": None
            }

        except Exception as error:
            return {
                "success": False,
                "intent": "general_chat",
                "reply": "I'm having trouble processing that request right now.",
                "error": type(error).__name__,
                "plan": None
            }
