"""Tests for the constrained Windows operation executor."""
import unittest
from unittest.mock import patch

from agents.windows import executor


class WindowsExecutorTests(unittest.TestCase):
    def test_apps_list_exposes_only_local_allowlist(self):
        result = executor.execute_operation("apps.list", {})
        self.assertTrue(result["ok"])
        self.assertEqual(
            {item["app_id"] for item in result["data"]},
            {"notepad", "calculator", "paint"},
        )

    def test_app_launch_uses_fixed_executable_without_shell(self):
        with patch.object(executor.platform, "system", return_value="Windows"), \
             patch.object(executor.subprocess, "Popen") as popen, \
             patch.dict("os.environ", {"SystemRoot": r"C:\Windows"}):
            result = executor.execute_operation("apps.launch", {"app_id": "notepad"})

        self.assertTrue(result["ok"])
        args, kwargs = popen.call_args
        self.assertIn("System32", args[0][0])
        self.assertTrue(args[0][0].endswith("notepad.exe"))
        self.assertFalse(kwargs["shell"])
        self.assertTrue(kwargs["close_fds"])

    def test_arbitrary_app_id_is_never_launched(self):
        with patch.object(executor.subprocess, "Popen") as popen:
            result = executor.execute_operation("apps.launch", {"app_id": "powershell"})
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "app_not_allowlisted")
        popen.assert_not_called()

    def test_extra_shell_arguments_are_rejected(self):
        with patch.object(executor.subprocess, "Popen") as popen:
            result = executor.execute_operation(
                "apps.launch",
                {"app_id": "notepad", "args": ["-Command", "whoami"]},
            )
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "invalid_arguments")
        popen.assert_not_called()

    def test_sensitive_operations_are_not_implemented(self):
        result = executor.execute_operation("system.shutdown", {})
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "executor_action_not_implemented")

    def test_non_windows_platform_fails_closed(self):
        with patch.object(executor.platform, "system", return_value="Linux"):
            with self.assertRaises(RuntimeError):
                executor._windows_system_executable("notepad.exe")


if __name__ == "__main__":
    unittest.main()
