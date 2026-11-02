"""Windows agent protocol tests: no real device or network access."""
import os
import time
import unittest
from unittest.mock import MagicMock, patch

from agents.windows import jarvis_agent


class WindowsAgentCommandTests(unittest.TestCase):
    def test_pairing_disables_http_redirects(self):
        response = MagicMock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "success": True, "device_id": "device-1", "device_token": "x" * 40
        }
        keyring = MagicMock()
        keyring.get_password.side_effect = ["device-1", "x" * 40]
        backend = MagicMock()
        backend.__class__.__module__ = "keyring.backends.Windows"
        with patch.object(jarvis_agent, "require_windows_credential_store", return_value=keyring), \\
             patch.object(jarvis_agent.requests, "post", return_value=response) as post, \\
             patch.object(jarvis_agent.platform, "node", return_value="test-pc"):
            jarvis_agent.pair("https://jarvis.example", "12345678")
        self.assertIs(post.call_args.kwargs["allow_redirects"], False)

    def test_remote_execution_requires_local_opt_in(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(jarvis_agent.remote_execution_opted_in())
        with patch.dict(os.environ, {"JARVIS_ENABLE_REMOTE_EXECUTION": "true"}):
            self.assertTrue(jarvis_agent.remote_execution_opted_in())

    def test_no_command_means_no_execution_or_ack(self):
        session = MagicMock()
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"success": True, "command": None}
        session.post.return_value = response

        with patch.object(jarvis_agent, "execute_operation") as execute:
            jarvis_agent.poll_and_execute_one(session, "https://jarvis.example", {})
        execute.assert_not_called()
        self.assertEqual(session.post.call_count, 1)
        self.assertIs(session.post.call_args.kwargs["allow_redirects"], False)

    def test_command_requires_server_execution_enabled(self):
        session = MagicMock()
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "success": True,
            "execution_enabled": False,
            "command": {
                "command_id": "cmd-1",
                "action": "device.status",
                "arguments": {},
                "expires_at": int(time.time()) + 60,
                "lease_expires_at": int(time.time()) + 90,
            },
        }
        session.post.return_value = response

        with patch.object(jarvis_agent, "execute_operation") as execute:
            jarvis_agent.poll_and_execute_one(session, "https://jarvis.example", {"device.status": True})
        execute.assert_not_called()
        self.assertEqual(session.post.call_count, 1)

    def test_ungranted_command_is_acknowledged_as_failed_without_execution(self):
        session = MagicMock()
        claim = MagicMock()
        claim.status_code = 200
        claim.json.return_value = {
            "success": True,
            "execution_enabled": True,
            "command": {
                "command_id": "cmd-2",
                "action": "apps.launch",
                "arguments": {"app_id": "notepad"},
                "expires_at": int(time.time()) + 60,
                "lease_expires_at": int(time.time()) + 90,
            },
        }
        ack = MagicMock()
        ack.status_code = 200
        session.post.side_effect = [claim, ack]

        with patch.object(jarvis_agent, "sync_permissions", return_value={"apps.launch": False}), \
             patch.object(jarvis_agent, "execute_operation") as execute:
            jarvis_agent.poll_and_execute_one(session, "https://jarvis.example", {"apps.launch": True})

        execute.assert_not_called()
        self.assertEqual(session.post.call_count, 2)
        self.assertEqual(session.post.call_args_list[1].kwargs["json"]["status"], "failed")
        self.assertEqual(session.post.call_args_list[1].kwargs["json"]["result_code"], "permission_not_granted")

    def test_safe_command_executes_and_acknowledges_result(self):
        session = MagicMock()
        claim = MagicMock()
        claim.status_code = 200
        claim.json.return_value = {
            "success": True,
            "execution_enabled": True,
            "command": {
                "command_id": "cmd-3",
                "action": "apps.launch",
                "arguments": {"app_id": "notepad"},
                "expires_at": int(time.time()) + 60,
                "lease_expires_at": int(time.time()) + 90,
            },
        }
        ack = MagicMock()
        ack.status_code = 200
        session.post.side_effect = [claim, ack]

        with patch.object(jarvis_agent, "sync_permissions", return_value={"apps.launch": True}), \
             patch.object(jarvis_agent, "execute_operation", return_value={"ok": True, "code": "app_launched"}) as execute:
            jarvis_agent.poll_and_execute_one(session, "https://jarvis.example", {"apps.launch": True})

        execute.assert_called_once_with("apps.launch", {"app_id": "notepad"})
        self.assertEqual(session.post.call_count, 2)
        self.assertEqual(session.post.call_args_list[1].kwargs["json"]["status"], "completed")
        self.assertIs(session.post.call_args_list[0].kwargs["allow_redirects"], False)
        self.assertIs(session.post.call_args_list[1].kwargs["allow_redirects"], False)

    def test_malformed_command_id_is_never_executed_or_acknowledged(self):
        session = MagicMock()
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "success": True,
            "execution_enabled": True,
            "command": {
                "command_id": "cmd/../../unexpected",
                "action": "apps.launch",
                "arguments": {"app_id": "notepad"},
                "expires_at": int(time.time()) + 60,
                "lease_expires_at": int(time.time()) + 90,
            },
        }
        session.post.return_value = response

        with patch.object(jarvis_agent, "execute_operation") as execute:
            jarvis_agent.poll_and_execute_one(
                session, "https://jarvis.example", {"apps.launch": True}
            )

        execute.assert_not_called()
        self.assertEqual(session.post.call_count, 1)

    def test_expired_claim_lease_is_never_executed(self):
        session = MagicMock()
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "success": True,
            "execution_enabled": True,
            "command": {
                "command_id": "cmd-lease-expired",
                "action": "apps.launch",
                "arguments": {"app_id": "notepad"},
                "expires_at": int(time.time()) + 60,
                "lease_expires_at": int(time.time()) - 1,
            },
        }
        session.post.return_value = response

        with patch.object(jarvis_agent, "execute_operation") as execute:
            jarvis_agent.poll_and_execute_one(session, "https://jarvis.example", {"apps.launch": True})
        execute.assert_not_called()
        self.assertEqual(session.post.call_count, 1)

    def test_expired_command_is_never_executed(self):
        session = MagicMock()
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "success": True,
            "execution_enabled": True,
            "command": {
                "command_id": "cmd-expired",
                "action": "apps.launch",
                "arguments": {"app_id": "notepad"},
                "expires_at": int(time.time()) - 1,
                "lease_expires_at": int(time.time()) + 90,
            },
        }
        session.post.return_value = response

        with patch.object(jarvis_agent, "execute_operation") as execute:
            jarvis_agent.poll_and_execute_one(session, "https://jarvis.example", {"apps.launch": True})
        execute.assert_not_called()
        self.assertEqual(session.post.call_count, 1)


if __name__ == "__main__":
    unittest.main()
