"""JARVIS task planning engine."""

import json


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

            if len(steps) > 10:
                raise ValueError("Too many plan steps.")

            for index, step in enumerate(steps, start=1):
                if not isinstance(step, dict):
                    raise ValueError("Invalid step.")

                if not isinstance(step.get("action"), str):
                    raise ValueError("Invalid step action.")

                step["step"] = index
                step["requires_confirmation"] = bool(
                    step.get("requires_confirmation", True)
                )

            return {
                "success": True,
                "goal": str(plan.get("goal", request.strip()))[:500],
                "steps": steps
            }

        except Exception as error:
            return {
                "success": False,
                "steps": [],
                "error": str(error)[:300]
            }
