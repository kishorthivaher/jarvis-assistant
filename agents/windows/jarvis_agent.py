"""JARVIS Windows device agent: secure pairing, heartbeat and gated operations.

Remote execution requires explicit local opt-in and independent server flags.
The executor enforces a fixed, structured Windows action allowlist.
"""
import argparse
import getpass
import os
import platform
import re
import secrets
import sys
import time
from urllib.parse import urlsplit

import requests

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from agents.windows.executor import execute_operation

SERVICE_PREFIX = "JARVIS Device Agent"
HEARTBEAT_SECONDS = 60
RECONNECT_MAX_SECONDS = 300
REQUEST_TIMEOUT = 15


def require_success_response(response):
    """Reject redirects explicitly; requests.raise_for_status ignores 3xx."""
    if 300 <= response.status_code < 400:
        raise RuntimeError("JARVIS endpoint returned an unexpected redirect.")
    response.raise_for_status()
    if not 200 <= response.status_code < 300:
        raise RuntimeError("JARVIS endpoint did not return a successful response.")


def next_reconnect_delay(current_delay):
    """Return bounded exponential backoff for transient connection failures."""
    if type(current_delay) is not int or current_delay < HEARTBEAT_SECONDS:
        raise ValueError("Reconnect delay must be an integer >= HEARTBEAT_SECONDS.")
    return min(current_delay * 2, RECONNECT_MAX_SECONDS)


def base_url_from_environment():
    value = os.environ.get("JARVIS_BASE_URL", "").strip().rstrip("/")
    if not value:
        raise RuntimeError("Set JARVIS_BASE_URL to your JARVIS website URL.")
    parsed = urlsplit(value)
    local_http = parsed.hostname in {"localhost", "127.0.0.1"} and parsed.scheme == "http"
    if parsed.scheme != "https" and not local_http:
        raise RuntimeError("JARVIS_BASE_URL must use HTTPS.")
    if not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise RuntimeError("JARVIS_BASE_URL is invalid.")
    return value


def credential_service(base_url):
    return SERVICE_PREFIX + " " + base_url


def require_windows_credential_store():
    try:
        import keyring
    except ImportError as error:
        raise RuntimeError("Install the Windows agent requirements before pairing.") from error
    if sys.platform != "win32":
        raise RuntimeError("The JARVIS Windows agent must run on Windows.")
    backend = keyring.get_keyring()
    module = backend.__class__.__module__
    if "Windows" not in module:
        raise RuntimeError(
            "Windows Credential Manager is unavailable. Refusing to store the device token."
        )
    return keyring


ROTATE_BEFORE_SECONDS = 14 * 24 * 60 * 60


def _store_credential_value(keyring, service, key, value):
    """Persist a staged secret in Windows Credential Manager and verify it."""
    keyring.set_password(service, key, value)
    if keyring.get_password(service, key) != value:
        raise RuntimeError("Could not verify secure credential storage.")


def _delete_credential_value(keyring, service, key):
    try:
        keyring.delete_password(service, key)
    except Exception:
        # A stale staged value is harmless: confirm is idempotent and the next
        # process start can safely retry and clean it up.
        pass


def rotate_device_credential(session, base_url, keyring, service, device_id,
                             credential_expires_at, now=None):
    """Rotate before expiry; staged values survive crashes and lost responses."""
    now = int(time.time()) if now is None else now
    pending_token = keyring.get_password(service, "pending_device_token")
    nonce = keyring.get_password(service, "rotation_nonce")
    if pending_token:
        replacement_token = pending_token
    else:
        if credential_expires_at is not None and (
            type(credential_expires_at) is not int
            or credential_expires_at - now > ROTATE_BEFORE_SECONDS
        ):
            return session.headers["Authorization"][7:], credential_expires_at

        if not nonce:
            nonce = secrets.token_urlsafe(32)
            _store_credential_value(keyring, service, "rotation_nonce", nonce)

        old_token = session.headers.get("Authorization", "")
        if not old_token.startswith("Bearer "):
            raise RuntimeError("The current Windows device credential is unavailable.")
        response = session.post(
            base_url + "/api/device-agent/credential/rotation/begin",
            json={"rotation_nonce": nonce},
            timeout=REQUEST_TIMEOUT,
            allow_redirects=False,
        )
        if response.status_code == 401:
            raise RuntimeError("Device credential expired or was revoked. Re-pair this PC.")
        require_success_response(response)
        body = response.json()
        replacement_token = body.get("replacement_token")
        if (
            body.get("success") is not True
            or body.get("device_id") != device_id
            or not isinstance(replacement_token, str)
            or len(replacement_token) < 32
        ):
            raise RuntimeError("JARVIS returned an invalid replacement credential.")
        _store_credential_value(
            keyring, service, "pending_device_token", replacement_token
        )

    confirm_response = requests.post(
        base_url + "/api/device-agent/credential/rotation/confirm",
        headers={"Authorization": "Bearer " + replacement_token},
        json={},
        timeout=REQUEST_TIMEOUT,
        allow_redirects=False,
    )
    if confirm_response.status_code == 401:
        raise RuntimeError("The staged replacement credential is invalid or its rotation window expired.")
    require_success_response(confirm_response)
    confirm_body = confirm_response.json()
    expiry = confirm_body.get("credential_expires_at")
    if (
        confirm_body.get("success") is not True
        or confirm_body.get("device_id") != device_id
        or type(expiry) is not int
        or expiry <= now
    ):
        raise RuntimeError("JARVIS did not confirm the replacement credential.")

    # Promote only after the server confirms; read-back protects against a
    # Credential Manager write failure. Old credentials remain until then.
    _store_credential_value(keyring, service, "device_token", replacement_token)
    _store_credential_value(keyring, service, "credential_expires_at", str(expiry))
    session.headers.update({"Authorization": "Bearer " + replacement_token})
    _delete_credential_value(keyring, service, "pending_device_token")
    _delete_credential_value(keyring, service, "rotation_nonce")
    print("JARVIS device credential rotated successfully.")
    return replacement_token, expiry


def pair(base_url, pairing_code, device_name=None):
    keyring = require_windows_credential_store()
    name = (device_name or platform.node() or "Windows PC").strip()[:80]
    response = requests.post(
        base_url + "/api/device-agent/claim",
        json={"pairing_code": pairing_code.strip(), "device_name": name, "platform": "windows"},
        timeout=REQUEST_TIMEOUT,
        allow_redirects=False,
    )
    require_success_response(response)
    body = response.json()
    if not body.get("success") or not body.get("device_id") or not body.get("device_token"):
        raise RuntimeError("JARVIS did not return a valid device credential.")

    service = credential_service(base_url)
    expiry = body.get("credential_expires_at")
    if (
        not isinstance(body["device_id"], str)
        or not body["device_id"]
        or not isinstance(body["device_token"], str)
        or len(body["device_token"]) < 32
        or type(expiry) is not int
        or expiry <= int(time.time())
    ):
        raise RuntimeError("JARVIS returned an invalid device credential.")

    # A fresh pairing must not inherit staged rotation state from an older
    # local pairing stored under the same server URL.
    _delete_credential_value(keyring, service, "pending_device_token")
    _delete_credential_value(keyring, service, "rotation_nonce")
    _store_credential_value(keyring, service, "device_id", body["device_id"])
    _store_credential_value(keyring, service, "device_token", body["device_token"])
    _store_credential_value(keyring, service, "credential_expires_at", str(expiry))
    print("JARVIS Windows device paired successfully.")
    print("Device ID:", body["device_id"])
    print("The device token was stored in Windows Credential Manager.")


def sync_permissions(session, base_url):
    response = session.get(
        base_url + "/api/device-agent/permissions",
        timeout=REQUEST_TIMEOUT,
        allow_redirects=False,
    )
    if response.status_code == 401:
        raise RuntimeError("Device access was revoked or the token is invalid.")
    require_success_response(response)
    body = response.json()
    if not body.get("success") or body.get("platform") != "windows":
        raise RuntimeError("JARVIS returned an invalid permission snapshot.")
    permissions = body.get("permissions")
    if not isinstance(permissions, dict):
        raise RuntimeError("JARVIS returned malformed device permissions.")
    enabled = sorted(
        action for action, granted in permissions.items() if granted is True
    )
    print(
        "Permissions synced:",
        len(enabled),
        "enabled; remote execution remains disabled."
    )
    return permissions


def remote_execution_opted_in():
    return os.environ.get("JARVIS_ENABLE_REMOTE_EXECUTION", "").strip().lower() in {
        "1", "true", "yes", "on"
    }


def poll_and_execute_one(session, base_url, permissions):
    """Claim at most one approved operation and execute only the local allowlist."""
    response = session.post(
        base_url + "/api/device-agent/commands/claim",
        json={},
        timeout=REQUEST_TIMEOUT,
        allow_redirects=False,
    )
    if response.status_code == 503:
        print("Remote command relay is disabled on the JARVIS server.")
        return
    if response.status_code == 401:
        raise RuntimeError("Device access was revoked or the token is invalid.")
    require_success_response(response)
    body = response.json()
    if not body.get("success") or body.get("command") is None:
        return
    if body.get("execution_enabled") is not True:
        print("Received a command while execution was disabled; refusing to run it.")
        return

    command = body["command"]
    command_id = command.get("command_id")
    action = command.get("action")
    arguments = command.get("arguments")
    expires_at = command.get("expires_at")
    lease_expires_at = command.get("lease_expires_at")
    now = int(time.time())
    if (
        not isinstance(command_id, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", command_id)
        or not isinstance(action, str)
        or not isinstance(arguments, dict)
        or type(expires_at) is not int
        or expires_at <= now
        or type(lease_expires_at) is not int
        or lease_expires_at <= now
    ):
        print("Received malformed, expired, or unleased command; refusing to execute.")
        return

    # Refresh the grant immediately before execution; the server also
    # rechecks it atomically when the command is claimed.
    fresh_permissions = sync_permissions(session, base_url)
    if fresh_permissions.get(action) is not True:
        result = {"ok": False, "code": "permission_not_granted"}
    else:
        try:
            result = execute_operation(action, arguments)
        except Exception:
            result = {"ok": False, "code": "local_executor_error"}

    ok = result.get("ok") is True
    result_code = result.get("code", "operation_failed")
    if not isinstance(result_code, str):
        result_code = "operation_failed"
    result_code = "".join(ch for ch in result_code.lower() if ch.isalnum() or ch == "_")[:40]
    ack = session.post(
        base_url + "/api/device-agent/commands/" + command_id + "/ack",
        json={
            "status": "completed" if ok else "failed",
            "result_code": result_code or "operation_failed",
            "result_summary": result_code[:500],
        },
        timeout=REQUEST_TIMEOUT,
        allow_redirects=False,
    )
    if ack.status_code == 401:
        raise RuntimeError("Device access was revoked before command acknowledgement.")
    require_success_response(ack)
    print("Remote operation:", result_code, "(", "completed" if ok else "failed", ")")


def run_agent(base_url):
    keyring = require_windows_credential_store()
    service = credential_service(base_url)
    device_id = keyring.get_password(service, "device_id")
    token = keyring.get_password(service, "device_token")
    expiry_value = keyring.get_password(service, "credential_expires_at")
    if not device_id or not token:
        raise RuntimeError("This PC is not paired. Run the agent with --pair first.")

    print("JARVIS Windows agent started. Press Ctrl+C to stop.")
    session = requests.Session()
    session.headers.update({"Authorization": "Bearer " + token})
    expiry = int(expiry_value) if expiry_value and expiry_value.isdigit() else None
    # Apply the expiry policy before the first heartbeat. This also resumes
    # a staged rotation after restart and rotates legacy credentials (NULL expiry).
    # A due credential must not be allowed to fail heartbeat before rotation runs.
    _, expiry = rotate_device_credential(
        session, base_url, keyring, service, device_id, expiry
    )
    reconnect_delay = HEARTBEAT_SECONDS
    while True:
        try:
            response = session.post(
                base_url + "/api/device-agent/heartbeat", json={},
                timeout=REQUEST_TIMEOUT, allow_redirects=False,
            )
            if response.status_code == 401:
                raise RuntimeError("Device access was revoked or the token is invalid.")
            require_success_response(response)
            heartbeat_body = response.json()
            server_expiry = heartbeat_body.get("credential_expires_at")
            if server_expiry is not None and type(server_expiry) is not int:
                raise RuntimeError("JARVIS returned an invalid credential expiry.")
            expiry = server_expiry
            if expiry is not None:
                _store_credential_value(keyring, service, "credential_expires_at", str(expiry))
            _, expiry = rotate_device_credential(
                session, base_url, keyring, service, device_id, expiry
            )
            permissions = sync_permissions(session, base_url)
            if remote_execution_opted_in():
                poll_and_execute_one(session, base_url, permissions)
            if reconnect_delay != HEARTBEAT_SECONDS:
                print("JARVIS connection restored.")
            print("Heartbeat OK:", time.strftime("%H:%M:%S"))
            reconnect_delay = HEARTBEAT_SECONDS
            time.sleep(HEARTBEAT_SECONDS)
        except requests.RequestException as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            if status == 401:
                raise RuntimeError(
                    "Device access was revoked or the token is invalid. Re-pair this PC."
                ) from error
            print(
                "JARVIS connection unavailable:",
                type(error).__name__,
                "- retrying in",
                reconnect_delay,
                "seconds."
            )
            time.sleep(reconnect_delay)
            reconnect_delay = next_reconnect_delay(reconnect_delay)


def main():
    parser = argparse.ArgumentParser(description="JARVIS Windows device agent")
    parser.add_argument("--pair", action="store_true", help="Pair this PC with a one-time code")
    parser.add_argument("--device-name", help="Optional display name for this PC")
    args = parser.parse_args()
    base_url = base_url_from_environment()
    if args.pair:
        code = getpass.getpass("Enter the 8-digit JARVIS pairing code: ")
        pair(base_url, code, args.device_name)
        return
    run_agent(base_url)


if __name__ == "__main__":
    main()
