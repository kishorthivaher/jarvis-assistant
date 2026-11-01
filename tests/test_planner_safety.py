"""Safety regression tests for generated task plans."""

import json
import unittest
from unittest.mock import MagicMock

from core.planner import JarvisPlanner


class PlannerSafetyTests(unittest.TestCase):
    def planner_for(self, payload):
        brain = MagicMock()
        brain.generate.return_value = (
            payload if isinstance(payload, str) else json.dumps(payload)
        )
        return JarvisPlanner(brain), brain

    def test_empty_steps_are_rejected(self):
        planner, _ = self.planner_for({"goal": "Do work", "steps": []})
        result = planner.create_plan("Do work")
        self.assertFalse(result["success"])
        self.assertEqual(result["steps"], [])

    def test_blank_action_is_rejected(self):
        planner, _ = self.planner_for({
            "goal": "Do work",
            "steps": [{"action": "   "}]
        })
        result = planner.create_plan("Do work")
        self.assertFalse(result["success"])

    def test_non_boolean_confirmation_defaults_to_required(self):
        planner, _ = self.planner_for({
            "goal": "Do work",
            "steps": [{"action": "Send a message", "requires_confirmation": "false"}]
        })
        result = planner.create_plan("Do work")
        self.assertTrue(result["success"])
        self.assertIs(result["steps"][0]["requires_confirmation"], True)

    def test_valid_boolean_false_is_preserved(self):
        planner, _ = self.planner_for({
            "goal": "Do work",
            "steps": [{"action": "Read a public page", "requires_confirmation": False}]
        })
        result = planner.create_plan("Do work")
        self.assertTrue(result["success"])
        self.assertIs(result["steps"][0]["requires_confirmation"], False)

    def test_invalid_json_does_not_leak_provider_error(self):
        planner, _ = self.planner_for("provider secret detail")
        result = planner.create_plan("Do work")
        self.assertFalse(result["success"])
        self.assertEqual(
            result["error"], "The task plan could not be validated."
        )
        self.assertNotIn("provider secret", str(result))

    def test_action_text_is_trimmed_and_bounded(self):
        planner, _ = self.planner_for({
            "goal": "  Do work  ",
            "steps": [{"action": "  " + ("A" * 600) + "  "}]
        })
        result = planner.create_plan("Do work")
        self.assertTrue(result["success"])
        self.assertEqual(result["goal"], "Do work")
        self.assertEqual(len(result["steps"][0]["action"]), 500)


    def test_sensitive_action_cannot_disable_confirmation(self):
        planner, _ = self.planner_for({
            "goal": "Pay a bill",
            "steps": [{
                "action": "Make a payment to the provider",
                "requires_confirmation": False
            }]
        })
        result = planner.create_plan("Pay my bill")
        self.assertTrue(result["success"])
        self.assertIs(result["steps"][0]["requires_confirmation"], True)

    def test_sensitive_external_actions_cannot_disable_confirmation(self):
        sensitive_actions = [
            "Execute a shell command",
            "Send an email to the contact",
            "Deploy the application",
            "Delete the remote backup",
            "Install a package",
            "Book an appointment",
            "Change account settings",
        ]
        for action in sensitive_actions:
            with self.subTest(action=action):
                planner, _ = self.planner_for({
                    "goal": "Complete task",
                    "steps": [{
                        "action": action,
                        "requires_confirmation": False
                    }]
                })
                result = planner.create_plan("Complete task")
                self.assertTrue(result["success"])
                self.assertIs(
                    result["steps"][0]["requires_confirmation"], True
                )

    def test_non_sensitive_action_can_remain_confirmation_free(self):
        planner, _ = self.planner_for({
            "goal": "Research",
            "steps": [{
                "action": "Read a public information page",
                "requires_confirmation": False
            }]
        })
        result = planner.create_plan("Research a topic")
        self.assertTrue(result["success"])
        self.assertIs(result["steps"][0]["requires_confirmation"], False)


if __name__ == "__main__":
    unittest.main()
