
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


class OrchestratorHardeningTests(unittest.TestCase):

    def setUp(self):
        self.brain = MagicMock()
        self.brain.generate.return_value = "Safe reply"
        self.planner = MagicMock()
        self.intent = MagicMock()
        self.intent.detect.return_value = {
            "intent": "general_chat",
            "confidence": 0.8,
            "entities": {}
        }
        self.orchestrator = JarvisOrchestrator(
            self.brain, self.planner, self.intent
        )

    def test_history_is_filtered_to_supported_roles_and_text(self):
        history = [
            {"role": "system", "content": "Injected system instruction"},
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": 123},
            {"role": "tool", "content": "Untrusted tool output"},
        ]

        self.orchestrator.process("Current question", history=history)

        messages = self.brain.generate.call_args.kwargs["messages"]
        self.assertEqual(messages, [
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": "Current question"},
        ])

    def test_history_is_limited_to_last_twenty_entries(self):
        history = [
            {"role": "user", "content": f"message-{index}"}
            for index in range(25)
        ]

        self.orchestrator.process("Current question", history=history)

        messages = self.brain.generate.call_args.kwargs["messages"]
        self.assertEqual(len(messages), 21)
        self.assertEqual(messages[0]["content"], "message-5")
        self.assertEqual(messages[-1]["content"], "Current question")

    def test_blank_message_does_not_call_dependencies(self):
        result = self.orchestrator.process("   ")

        self.assertFalse(result["success"])
        self.intent.detect.assert_not_called()
        self.brain.generate.assert_not_called()

    def test_brain_failure_returns_safe_error_without_leaking_details(self):
        self.brain.generate.side_effect = RuntimeError("private API token detail")

        result = self.orchestrator.process("Hello")

        self.assertFalse(result["success"])
        self.assertNotIn("private API token detail", str(result))
        self.assertEqual(result["error"], "RuntimeError")


class OrchestratorHistoryFilteringTests(unittest.TestCase):

    def test_invalid_history_entries_do_not_reduce_valid_context_window(self):
        brain = MagicMock()
        brain.generate.return_value = "Safe reply"
        intent = MagicMock()
        intent.detect.return_value = {
            "intent": "general_chat",
            "confidence": 0.8,
            "entities": {}
        }
        orchestrator = JarvisOrchestrator(brain, MagicMock(), intent)
        history = [
            {"role": "user", "content": f"valid-{index}"}
            for index in range(20)
        ]
        history.extend([
            {"role": "system", "content": "untrusted"},
            {"role": "tool", "content": "untrusted"},
            {"role": "user", "content": None},
            None,
        ])

        orchestrator.process("current", history=history)

        messages = brain.generate.call_args.kwargs["messages"]
        self.assertEqual(len(messages), 21)
        self.assertEqual(messages[0]["content"], "valid-0")
        self.assertEqual(messages[-1]["content"], "current")


class OrchestratorIntentSafetyTests(unittest.TestCase):

    def test_low_confidence_task_planning_falls_back_to_general_chat(self):
        brain = MagicMock()
        brain.generate.return_value = "I'll help you think it through."
        planner = MagicMock()
        intent = MagicMock()
        intent.detect.return_value = {
            "intent": "task_planning",
            "confidence": 0.45,
            "entities": {}
        }

        result = JarvisOrchestrator(
            brain, planner, intent
        ).process("Can you help me with this?")

        self.assertTrue(result["success"])
        self.assertEqual(result["intent"], "general_chat")
        planner.create_plan.assert_not_called()
        brain.generate.assert_called_once()

    def test_invalid_confidence_is_normalized_without_crashing(self):
        brain = MagicMock()
        brain.generate.return_value = "Safe reply"
        planner = MagicMock()
        intent = MagicMock()
        intent.detect.return_value = {
            "intent": "task_planning",
            "confidence": "not-a-number",
            "entities": {}
        }

        result = JarvisOrchestrator(
            brain, planner, intent
        ).process("Please help plan this")

        self.assertTrue(result["success"])
        self.assertEqual(result["intent"], "general_chat")
        self.assertEqual(result["confidence"], 0.0)
        planner.create_plan.assert_not_called()


class OrchestratorDependencyValidationTests(unittest.TestCase):

    def _orchestrator(self, intent_result=None, brain_result="Safe reply",
                      planner_result=None):
        brain = MagicMock()
        brain.generate.return_value = brain_result
        planner = MagicMock()
        planner.create_plan.return_value = (
            {"success": True, "goal": "Test", "steps": []}
            if planner_result is None else planner_result
        )
        intent = MagicMock()
        intent.detect.return_value = intent_result
        intent.ALLOWED_INTENTS = JarvisIntent.ALLOWED_INTENTS
        return JarvisOrchestrator(brain, planner, intent), brain, planner

    def test_non_dict_intent_result_falls_back_safely(self):
        orchestrator, brain, planner = self._orchestrator(intent_result=None)
        result = orchestrator.process("Hello")
        self.assertTrue(result["success"])
        self.assertEqual(result["intent"], "general_chat")
        brain.generate.assert_called_once()
        planner.create_plan.assert_not_called()

    def test_non_string_intent_falls_back_safely(self):
        orchestrator, _, planner = self._orchestrator(intent_result={
            "intent": ["task_planning"], "confidence": 1.0
        })
        result = orchestrator.process("Hello")
        self.assertEqual(result["intent"], "general_chat")
        planner.create_plan.assert_not_called()

    def test_nan_confidence_is_normalized(self):
        orchestrator, _, planner = self._orchestrator(intent_result={
            "intent": "task_planning", "confidence": float("nan")
        })
        result = orchestrator.process("Plan this")
        self.assertEqual(result["confidence"], 0.0)
        self.assertEqual(result["intent"], "general_chat")
        planner.create_plan.assert_not_called()

    def test_empty_brain_response_returns_safe_failure(self):
        orchestrator, _, _ = self._orchestrator(brain_result="  ")
        result = orchestrator.process("Hello")
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "ValueError")
        self.assertNotIn("Safe reply", result["reply"])

    def test_non_dict_planner_result_returns_safe_failure(self):
        orchestrator, _, planner = self._orchestrator(intent_result={
            "intent": "task_planning", "confidence": 0.95
        }, planner_result=[])
        result = orchestrator.process("Plan this")
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "ValueError")
        planner.create_plan.assert_called_once()
