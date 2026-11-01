"""Unit tests for the JARVIS platform operation allowlist."""

import unittest

from device_control.permissions import (
    ANDROID_ACTIONS,
    WINDOWS_ACTIONS,
    requires_owner_confirmation,
    supported_actions,
    validate_operation,
)


class DevicePermissionPolicyTests(unittest.TestCase):
    def test_windows_has_full_approved_control_allowlist(self):
        self.assertIn("apps.launch", WINDOWS_ACTIONS)
        self.assertIn("volume.set", WINDOWS_ACTIONS)
        self.assertIn("system.shutdown", WINDOWS_ACTIONS)
        self.assertNotIn("shell.execute", WINDOWS_ACTIONS)

    def test_android_is_limited_to_approved_mobile_operations(self):
        self.assertIn("notifications.list", ANDROID_ACTIONS)
        self.assertIn("apps.launch", ANDROID_ACTIONS)
        self.assertNotIn("system.shutdown", ANDROID_ACTIONS)
        self.assertNotIn("shell.execute", ANDROID_ACTIONS)

    def test_unknown_platform_has_no_operations(self):
        self.assertEqual(supported_actions("linux"), frozenset())

    def test_unknown_or_cross_platform_operation_is_rejected(self):
        self.assertEqual(
            validate_operation("android", "system.shutdown", {}),
            (False, "operation_not_supported"),
        )
        self.assertEqual(
            validate_operation("windows", "shell.execute", {"command": "whoami"}),
            (False, "operation_not_supported"),
        )

    def test_app_launch_requires_only_a_bounded_app_identifier(self):
        self.assertEqual(
            validate_operation("windows", "apps.launch", {"app_id": "notepad"}),
            (True, "ok"),
        )
        self.assertEqual(
            validate_operation(
                "windows", "apps.launch",
                {"app_id": "notepad", "path": "C:\\Windows\\System32"},
            ),
            (False, "invalid_arguments"),
        )
        self.assertEqual(
            validate_operation("windows", "apps.launch", {"app_id": ""}),
            (False, "invalid_app_id"),
        )

    def test_volume_level_is_integer_between_zero_and_one_hundred(self):
        self.assertEqual(
            validate_operation("windows", "volume.set", {"level": 55}),
            (True, "ok"),
        )
        self.assertEqual(
            validate_operation("windows", "volume.set", {"level": 101}),
            (False, "invalid_volume_level"),
        )
        self.assertEqual(
            validate_operation("windows", "volume.set", {"level": True}),
            (False, "invalid_volume_level"),
        )

    def test_sensitive_operations_require_fresh_owner_confirmation(self):
        for action in (
            "screenshot.capture", "notifications.list", "system.restart",
            "system.shutdown", "system.lock",
        ):
            with self.subTest(action=action):
                self.assertTrue(requires_owner_confirmation(action))

        self.assertFalse(requires_owner_confirmation("device.status"))


if __name__ == "__main__":
    unittest.main()
