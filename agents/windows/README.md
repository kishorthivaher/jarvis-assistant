# JARVIS Windows Agent

Windows companion agent for the `feature/universal-device-control` development branch.

## Implemented capabilities

- Claims a one-time 8-digit pairing code from the JARVIS website.
- Stores the device ID and bearer token in Windows Credential Manager using Python `keyring`; refuses plaintext fallback.
- Sends authenticated heartbeat and synchronizes this device's permission grants.
- Supports an optional remote-operation poll/execute/ack loop. It is disabled unless the local machine has `JARVIS_ENABLE_REMOTE_EXECUTION=true` and the server independently has both `JARVIS_DEVICE_COMMAND_RELAY_ENABLED=true` and `JARVIS_DEVICE_EXECUTOR_ENABLED=true`.
- Revalidates the device permission snapshot immediately before local execution and checks command expiry and the 90-second claim lease.
- Uses an allowlisted executor only: `device.status`, `apps.list`, and `apps.launch` for Notepad, Calculator, and Paint. App launches use absolute System32 paths with `shell=False`.

## Setup

1. Install Python 3.11 or newer on Windows.
2. Open PowerShell in this directory and run `py -m pip install -r requirements.txt`.
3. Set the development JARVIS URL: `$env:JARVIS_BASE_URL = "https://your-dev-host"`.
4. In the JARVIS website, open Devices and create a one-time pairing code.
5. Pair this PC: `py jarvis_agent.py --pair`.
6. Start heartbeat and permission sync: `py jarvis_agent.py`.

The agent never prints or writes the device token to a plaintext configuration file. It stops when the server revokes the credential.

## Operation safety boundary

- Every command must be created from the authenticated website, pass the per-device capability grant, receive explicit owner approval, and be claimed while valid.
- The local executor validates platform, action, and exact structured arguments again. It does not invoke PowerShell, a shell, arbitrary executable paths, scripts, or arbitrary command strings.
- Only the three fixed app IDs are launchable. Screenshot, media, volume, lock, sleep, restart, shutdown, file access, and notifications are not implemented by this Windows executor.
- A claimed operation has a 90-second lease. Expired leases are not replayed because an app launch may already have happened before an agent crash.
- Cancellation is available only before claim; cancellation cannot guarantee stopping an operation already in progress.

## Testing and deployment warning

Automated tests cover opt-in, relay gating, permission revalidation, safe execution, expiry, lease handling, and acknowledgement. Physical Windows end-to-end tests and a security review are still pending.

**Keep all three execution switches OFF during normal development and production.** Do not enable them on the live Render service. Real-device testing must use a dedicated development backend and an explicitly approved Windows test machine.
