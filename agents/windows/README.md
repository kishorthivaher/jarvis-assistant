# JARVIS Windows Agent

This is the first-stage Windows agent for the `feature/universal-device-control` development branch.

## Current capabilities

- Claims a one-time pairing code from the authenticated JARVIS website.
- Stores the returned device ID and bearer token in Windows Credential Manager through Python `keyring`.
- Sends an authenticated heartbeat every 60 seconds; the server enforces a per-device 10-second minimum interval.
- Synchronizes only this device's capability grants over an authenticated endpoint after each successful heartbeat.
- Stops if the server reports that the device token is revoked.

## Setup

1. Install Python 3.11 or newer on Windows.
2. Open PowerShell in this directory.
3. Install dependencies: `py -m pip install -r requirements.txt`.
4. Set the JARVIS website URL: `$env:JARVIS_BASE_URL = "https://your-jarvis-host"`.
5. In the JARVIS website, open Devices and create a one-time pairing code.
6. Pair this PC: `py jarvis_agent.py --pair`.
7. Start the heartbeat agent: `py jarvis_agent.py`.

The token is never written to a plaintext configuration file. The agent refuses to run if the Windows Credential Manager backend is unavailable.

## Security boundary

This bootstrap does not execute remote commands, open applications, capture screenshots, read files, or change system settings. The operation allowlist and per-device grants are groundwork only. A separate authenticated command relay, owner-confirmation flow, agent-side permission enforcement, and security review are required before remote operations can be enabled.


## Constrained local executor (not remotely wired)

`executor.py` currently supports only local device status, listing three fixed app IDs (`notepad`, `calculator`, `paint`), and launching those apps from Windows `System32` with `shell=False`. It rejects arbitrary app IDs and extra arguments. Screenshot, media, volume, lock, sleep, restart, and shutdown actions are not implemented. The executor is intentionally not connected to the remote command relay yet; the relay stays disabled by default until agent-side revalidation, idempotent claim/lease handling, and real-device security tests are complete.


## Optional remote-operation protocol (disabled by default)

The agent contains an opt-in poll/execute/ack loop. It runs only when the local machine has `JARVIS_ENABLE_REMOTE_EXECUTION=true`, and the server independently requires both `JARVIS_DEVICE_COMMAND_RELAY_ENABLED=true` and `JARVIS_DEVICE_EXECUTOR_ENABLED=true`. All three switches default to off. Before running a claimed command the agent checks the command expiry, checks the current server-side capability snapshot again, and delegates to the constrained executor. Unsupported operations fail closed. Do not enable these flags on production or on an untrusted development device; this stage still needs real Windows testing, lease/recovery hardening, and security review.


### Command lease and duplicate-launch protection

The claim response includes a server-issued 90-second `lease_expires_at` in addition to the command expiry. The agent refuses to execute a missing or expired lease, and the server rejects acknowledgements after the lease expires. If the agent crashes after claiming, the server marks the command failed on the next poll rather than automatically re-queueing it. This is intentional: `apps.launch` may already have taken effect, so retrying could launch a duplicate app. Owner cancellation is supported only before claim; after claim, the UI clearly warns that cancellation cannot guarantee stopping an operation already in progress.
