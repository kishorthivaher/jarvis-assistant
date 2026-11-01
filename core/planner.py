"""JARVIS task planning engine."""

import json
import re


class JarvisPlanner:
    """Convert user requests into structured action plans."""

    def __init__(self, brain):
        self.brain = brain

    def create_plan(self, request):
        if not isinstance(request, str) or not request.strip():
            return {
                "success": False,
                "steps": [],
                "error": "A valid request is required."
            }

        prompt = """
You are the planning engine of JARVIS.

Convert the user's request into a practical sequence of steps.

Return ONLY valid JSON in this format:
{
  "goal": "Short description",
  "steps": [
    {
      "step": 1,
      "action": "Description of the step",
      "requires_confirmation": true
    }
  ]
}

Rules:
- Planning only. Never claim an action was executed.
- Never invent completed actions or results.
- Mark payments and purchases as requiring confirmation.
- Mark file changes and external actions for appropriate permission checks.
- If the request is unclear, return a plan with one clarification step.
- Maximum 10 steps.
"""

        try:
            response = self.brain.generate(
                messages=[
                    {
                        "role": "user",
                        "content": request.strip()
                    }
                ],
                system_prompt=prompt,
                temperature=0.2,
                max_tokens=1200
            )

            plan = json.loads(response)

            if not isinstance(plan, dict):
                raise ValueError("Invalid plan format.")

            steps = plan.get("steps")

            if not isinstance(steps, list):
                raise ValueError("Plan steps are missing.")

            if not steps:
                raise ValueError("Plan must contain at least one step.")

            if len(steps) > 10:
                raise ValueError("Too many plan steps.")

            for index, step in enumerate(steps, start=1):
                if not isinstance(step, dict):
                    raise ValueError("Invalid step.")

                action = step.get("action")
                if not isinstance(action, str) or not action.strip():
                    raise ValueError("Invalid step action.")

                step["step"] = index
                step["action"] = action.strip()[:500]
                confirmation = step.get("requires_confirmation", True)
                confirmation = (
                    confirmation if isinstance(confirmation, bool) else True
                )
                action_lower = step["action"].casefold()
                sensitive_action_pattern = (
                    r"\b(?:pay|payment|purchase|buy|order|withdraw|transfer|"
                    r"delete|remove|erase|overwrite|write|create|modify|edit|"
                    r"send|email|message|share|publish|upload|download|"
                    r"book|reserve|cancel|subscribe|unsubscribe|"
                    r"install|uninstall|deploy|execute|run|shell|terminal|"
                    r"command|configure|change|reset|update|grant|revoke|"
                    r"login|log in)\b"
                )
                if re.search(sensitive_action_pattern, action_lower):
                    confirmation = True
                step["requires_confirmation"] = confirmation

            goal = plan.get("goal", request.strip())
            if not isinstance(goal, str) or not goal.strip():
                goal = request.strip()

            return {
                "success": True,
                "goal": goal.strip()[:500],
                "steps": steps
            }

        except Exception:
            return {
                "success": False,
                "steps": [],
                "error": "The task plan could not be validated."
            }
