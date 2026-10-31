
"""Automated tests for JARVIS AI core modules."""

import json
import unittest
from unittest.mock import MagicMock

from core.brain import JarvisBrain
from core.planner import JarvisPlanner
from core.intent import JarvisIntent
from core.orchestrator import JarvisOrchestrator


class BrainTests(unittest.TestCase):

    def test_brain_without_api_key(self):
        brain = JarvisBrain(api_key="")

        self.assertFalse(brain.is_ready())

    def test_brain_with_api_key(self):
        brain = JarvisBrain(api_key="test-key")

        self.assertTrue(brain.is_ready())

    def test_brain_rejects_empty_messages(self):
        brain = JarvisBrain(api_key="test-key")

        with self.assertRaises(ValueError):
            brain.generate([])


class PlannerTests(unittest.TestCase):

    def test_create_plan_success(self):
        brain = MagicMock()

        brain.generate.return_value = json.dumps({
            "goal": "Create a file",
            "steps": [
                {
                    "step": 1,
                    "action": "Prepare file",
                    "requires_confirmation": True
                }
            ]
        })

        planner = JarvisPlanner(brain)
        result = planner.create_plan("Create a file")

        self.assertTrue(result["success"])
        self.assertEqual(len(result["steps"]), 1)

    def test_create_plan_rejects_empty_request(self):
        brain = MagicMock()
        planner = JarvisPlanner(brain)

        result = planner.create_plan("")

        self.assertFalse(result["success"])
        brain.generate.assert_not_called()


class IntentTests(unittest.TestCase):

    def test_detect_payment_intent(self):
        brain = MagicMock()

        brain.generate.return_value = json.dumps({
            "intent": "make_payment",
            "confidence": 0.95,
            "entities": {}
        })

        intent = JarvisIntent(brain)
        result = intent.detect("Make a payment")

        self.assertEqual(result["intent"], "make_payment")
        self.assertEqual(result["confidence"], 0.95)

    def test_invalid_intent_falls_back(self):
        brain = MagicMock()

        brain.generate.return_value = json.dumps({
            "intent": "unknown_action",
            "confidence": 0.9,
            "entities": {}
        })

        intent = JarvisIntent(brain)
        result = intent.detect("Do something")

        self.assertEqual(result["intent"], "general_chat")


class OrchestratorTests(unittest.TestCase):

    def test_process_general_chat(self):
        brain = MagicMock()
        brain.generate.return_value = "Hello Boss!"

        planner = MagicMock()
        intent = MagicMock()

        intent.detect.return_value = {
            "intent": "general_chat",
            "confidence": 0.9,
            "entities": {}
        }

        orchestrator = JarvisOrchestrator(
            brain, planner, intent
        )

        result = orchestrator.process("Hello")

        self.assertTrue(result["success"])
        self.assertEqual(result["reply"], "Hello Boss!")

    def test_process_task_planning(self):
        brain = MagicMock()
        planner = MagicMock()

        planner.create_plan.return_value = {
            "success": True,
            "goal": "Create a file",
            "steps": []
        }

        intent = MagicMock()
        intent.detect.return_value = {
            "intent": "task_planning",
            "confidence": 0.9,
            "entities": {}
        }

        orchestrator = JarvisOrchestrator(
            brain, planner, intent
        )

        result = orchestrator.process("Plan a task")

        self.assertTrue(result["success"])
        self.assertEqual(result["intent"], "task_planning")
        planner.create_plan.assert_called_once()


if __name__ == "__main__":
    unittest.main()
