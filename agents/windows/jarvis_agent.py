"""JARVIS Windows device agent: secure pairing and heartbeat bootstrap.

This first-stage agent deliberately performs no remote command execution.
"""
import argparse
import getpass
import os
import platform
import sys
import time
from urllib.parse import urlsplit

import keyring
import requests

SERVICE_PREFIX = "JARVIS Device Agent"
HEARTBEAT_SECONDS = 60
REQUEST_TIMEOUT = 15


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
    if sys.platform != "win32":
        raise RuntimeError("The JARVIS Windows agent must run on Windows.")
    backend = keyring.get_keyring()
    module = backend.__class__.__module__
    if "Windows" not in module:
        raise RuntimeError(
            "Windows Credential Manager is unavailable. Refusing to store the device token."
        )


def pair(base_url, pairing_code, device_name=None):
    require_windows_credential_store()
    name = (device_name or platform.node() or "Windows PC").strip()[:80]
    response = requests.post(
        base_url + "/api/device-agent/claim",
        json={"pairing_code": pairing_code.strip(), "device_name": name, "platform": "windows"},
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    body = response.json()
    if not body.get("success") or not body.get("device_id") or not body.get("device_token"):
        raise RuntimeError("JARVIS did not return a valid device credential.")

    service = credential_service(base_url)
    keyring.set_password(service, "device_id", body["device_id"])
    keyring.set_password(service, "device_token", body["device_token"])
    if (
        keyring.get_password(service, "device_id") != body["device_id"]
        or keyring.get_password(service, "device_token") != body["device_token"]
    ):
        keyring.delete_password(service, "device_id")
        keyring.delete_password(service, "device_token")
        raise RuntimeError("Could not verify secure credential storage.")
    print("JARVIS Windows device paired successfully.")
    print("Device ID:", body["device_id"])
    print("The device token was stored in Windows Credential Manager.")


def sync_permissions(session, base_url):
    response = session.get(
        base_url + "/api/device-agent/permissions",
        timeout=REQUEST_TIMEOUT,
    )
    if response.status_code == 401:
        raise RuntimeError("Device access was revoked or the token is invalid.")
    response.raise_for_status()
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


def run_agent(base_url):
    require_windows_credential_store()
    service = credential_service(base_url)
    device_id = keyring.get_password(service, "device_id")
    token = keyring.get_password(service, "device_token")
    if not device_id or not token:
        raise RuntimeError("This PC is not paired. Run the agent with --pair first.")

    print("JARVIS Windows agent started. Press Ctrl+C to stop.")
    session = requests.Session()
    session.headers.update({"Authorization": "Bearer " + token})
    while True:
        try:
            response = session.post(
                base_url + "/api/device-agent/heartbeat", json={}, timeout=REQUEST_TIMEOUT
            )
            if response.status_code == 401:
                raise RuntimeError("Device access was revoked or the token is invalid.")
            response.raise_for_status()
            sync_permissions(session, base_url)
            print("Heartbeat OK:", time.strftime("%H:%M:%S"))
        except requests.RequestException as error:
            print("JARVIS connection unavailable:", type(error).__name__)
        time.sleep(HEARTBEAT_SECONDS)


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
