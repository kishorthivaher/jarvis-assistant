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
            "success": True, "device_id": "device-1", "device_token": "x" * 40,
            "credential_expires_at": int(time.time()) + 90 * 24 * 60 * 60
        }
        stored = {}
        keyring = MagicMock()
        keyring.set_password.side_effect = lambda service, key, value: stored.__setitem__(key, value)
        keyring.get_password.side_effect = lambda service, key: stored.get(key)
        with (
            patch.object(jarvis_agent, "require_windows_credential_store", return_value=keyring),
            patch.object(jarvis_agent.requests, "post", return_value=response) as post,
            patch.object(jarvis_agent.platform, "node", return_value="test-pc"),
        ):
            jarvis_agent.pair("https://jarvis.example", "12345678")
        self.assertIs(post.call_args.kwargs["allow_redirects"], False)

    def test_pairing_persists_and_verifies_credential_expiry(self):
        stored = {}
        keyring = MagicMock()
        keyring.set_password.side_effect = lambda service, key, value: stored.__setitem__(key, value)
        keyring.get_password.side_effect = lambda service, key: stored.get(key)
        response = MagicMock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "success": True,
            "device_id": "device-1",
            "device_token": "x" * 40,
            "credential_expires_at": int(time.time()) + 90 * 24 * 60 * 60,
        }
        with (
            patch.object(jarvis_agent, "require_windows_credential_store", return_value=keyring),
            patch.object(jarvis_agent.requests, "post", return_value=response),
            patch.object(jarvis_agent.platform, "node", return_value="test-pc"),
        ):
            jarvis_agent.pair("https://jarvis.example", "12345678")
        self.assertEqual(stored["device_id"], "device-1")
        self.assertEqual(stored["device_token"], "x" * 40)
        self.assertGreater(int(stored["credential_expires_at"]), int(time.time()))

    def test_repair_clears_stale_rotation_state_before_storing_new_credential(self):
        stored = {
            "pending_device_token": "stale-pending-token",
            "rotation_nonce": "stale-nonce",
        }
        keyring = MagicMock()
        keyring.set_password.side_effect = lambda service, key, value: stored.__setitem__(key, value)
        keyring.get_password.side_effect = lambda service, key: stored.get(key)
        keyring.delete_password.side_effect = lambda service, key: stored.pop(key, None)
        response = MagicMock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "success": True,
            "device_id": "device-new",
            "device_token": "new-token-" + ("n" * 40),
            "credential_expires_at": int(time.time()) + 90 * 24 * 60 * 60,
        }
        with (
            patch.object(jarvis_agent, "require_windows_credential_store", return_value=keyring),
            patch.object(jarvis_agent.requests, "post", return_value=response),
            patch.object(jarvis_agent.platform, "node", return_value="test-pc"),
        ):
            jarvis_agent.pair("https://jarvis.example", "12345678")
        self.assertNotIn("pending_device_token", stored)
        self.assertNotIn("rotation_nonce", stored)
        self.assertEqual(stored["device_id"], "device-new")

    def test_pairing_rejects_invalid_expiry_before_persisting_any_credential(self):
        stored = {}
        keyring = MagicMock()
        keyring.set_password.side_effect = lambda service, key, value: stored.__setitem__(key, value)
        keyring.get_password.side_effect = lambda service, key: stored.get(key)
        response = MagicMock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "success": True,
            "device_id": "device-1",
            "device_token": "x" * 40,
            "credential_expires_at": None,
        }
        with (
            patch.object(jarvis_agent, "require_windows_credential_store", return_value=keyring),
            patch.object(jarvis_agent.requests, "post", return_value=response),
            patch.object(jarvis_agent.platform, "node", return_value="test-pc"),
        ):
            with self.assertRaisesRegex(RuntimeError, "invalid device credential"):
                jarvis_agent.pair("https://jarvis.example", "12345678")
        self.assertEqual(stored, {})

    def test_rotation_saves_nonce_and_pending_token_before_confirmation(self):
        stored = {
            "device_id": "device-1",
            "device_token": "old-token-" + ("o" * 40),
        }
        keyring = MagicMock()
        keyring.get_password.side_effect = lambda service, key: stored.get(key)
        keyring.set_password.side_effect = lambda service, key, value: stored.__setitem__(key, value)
        keyring.delete_password.side_effect = lambda service, key: stored.pop(key, None)

        begin = MagicMock()
        begin.status_code = 200
        begin.raise_for_status.return_value = None
        begin.json.return_value = {
            "success": True,
            "device_id": "device-1",
            "replacement_token": "new-token-" + ("n" * 40),
        }
        confirm = MagicMock()
        confirm.status_code = 200
        confirm.raise_for_status.return_value = None
        confirm.json.return_value = {
            "success": True,
            "device_id": "device-1",
            "credential_expires_at": 9000,
        }
        session = MagicMock()
        session.headers = {"Authorization": "Bearer " + stored["device_token"]}
        session.post.return_value = begin

        with patch.object(jarvis_agent.requests, "post", return_value=confirm) as confirm_post:
            token, expiry = jarvis_agent.rotate_device_credential(
                session, "https://jarvis.example", keyring, "service",
                "device-1", None, now=1000
            )

        self.assertEqual(token, "new-token-" + ("n" * 40))
        self.assertEqual(expiry, 9000)
        self.assertEqual(session.post.call_count, 1)
        saved_nonce = next(
            call.args[2] for call in keyring.set_password.call_args_list
            if call.args[1] == "rotation_nonce"
        )
        self.assertEqual(
            session.post.call_args.kwargs["json"]["rotation_nonce"],
            saved_nonce,
        )
        self.assertEqual(confirm_post.call_args.kwargs["headers"]["Authorization"], "Bearer " + token)
        self.assertEqual(session.headers["Authorization"], "Bearer " + token)
        self.assertEqual(stored["device_token"], token)
        self.assertNotIn("pending_device_token", stored)
        self.assertNotIn("rotation_nonce", stored)

    def test_rotation_resumes_saved_pending_token_without_restarting_begin(self):
        stored = {
            "device_id": "device-1",
            "device_token": "old-token-" + ("o" * 40),
            "pending_device_token": "new-token-" + ("n" * 40),
            "rotation_nonce": "saved-nonce",
        }
        keyring = MagicMock()
        keyring.get_password.side_effect = lambda service, key: stored.get(key)
        keyring.set_password.side_effect = lambda service, key, value: stored.__setitem__(key, value)
        keyring.delete_password.side_effect = lambda service, key: stored.pop(key, None)
        confirm = MagicMock()
        confirm.status_code = 200
        confirm.raise_for_status.return_value = None
        confirm.json.return_value = {
            "success": True,
            "device_id": "device-1",
            "credential_expires_at": 9000,
        }
        session = MagicMock()
        session.headers = {"Authorization": "Bearer " + stored["device_token"]}
        with patch.object(jarvis_agent.requests, "post", return_value=confirm) as confirm_post:
            token, _ = jarvis_agent.rotate_device_credential(
                session, "https://jarvis.example", keyring, "service",
                "device-1", 1000, now=1000
            )
        session.post.assert_not_called()
        self.assertEqual(token, stored["device_token"])
        self.assertEqual(confirm_post.call_count, 1)
        self.assertNotIn("pending_device_token", stored)

    def test_rotation_keeps_current_token_when_not_yet_due(self):
        stored = {"device_token": "old-token"}
        keyring = MagicMock()
        keyring.get_password.side_effect = lambda service, key: stored.get(key)
        session = MagicMock()
        session.headers = {"Authorization": "Bearer old-token"}
        token, expiry = jarvis_agent.rotate_device_credential(
            session, "https://jarvis.example", keyring, "service",
            "device-1", 3_000_000, now=1000
        )
        self.assertEqual(token, "old-token")
        self.assertEqual(expiry, 3_000_000)
        session.post.assert_not_called()

    def test_agent_applies_rotation_policy_before_first_heartbeat(self):
        stored = {
            "device_id": "device-1",
            "device_token": "old-token",
            "credential_expires_at": "1000000",
        }
        keyring = MagicMock()
        keyring.get_password.side_effect = lambda service, key: stored.get(key)
        session = MagicMock()
        response = MagicMock()
        response.status_code = 401
        events = []

        def rotate(*args, **kwargs):
            events.append("rotate")
            return "old-token", 1000000

        def heartbeat(*args, **kwargs):
            events.append("heartbeat")
            return response

        session.post.side_effect = heartbeat
        with (
            patch.object(jarvis_agent, "require_windows_credential_store", return_value=keyring),
            patch.object(jarvis_agent.requests, "Session", return_value=session),
            patch.object(jarvis_agent, "rotate_device_credential", side_effect=rotate) as rotate_call,
        ):
            with self.assertRaises(RuntimeError):
                jarvis_agent.run_agent("https://jarvis.example")

        self.assertEqual(events, ["rotate", "heartbeat"])
        rotate_call.assert_called_once_with(
            session, "https://jarvis.example", keyring,
            jarvis_agent.credential_service("https://jarvis.example"),
            "device-1", 1000000,
        )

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
