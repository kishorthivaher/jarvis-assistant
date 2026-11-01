# JARVIS Universal Device Control

Development branch: `feature/universal-device-control`

## Current stage: website device management, gated Windows command execution, lease recovery/cancellation, and Android pairing, foreground/background permission-sync client implemented; Android remote execution and physical-device testing pending

The additive schema is created by `init_db()` and documented in `schema.sql`. Device access uses three owner-controlled slots:

- One Android **owner mobile** slot, excluded from the two additional-device slots.
- One **temporary** non-owner device slot. The owner selects 1–720 hours; the server expires and rejects the token after that deadline.
- One **permanent** non-owner device slot. It remains active until the owner revokes it.
- The authenticated website session can bootstrap only one Android owner-mobile slot. After it is paired, additional Windows/Android pairing codes are accepted only from that owner's bearer token via `/api/device-agent/pairing`; the website endpoint rejects additional-device requests.
- The owner mobile chooses Temporary (1–720 hours) or Permanent access and the target platform. A five-minute, one-use pairing code is restricted to the chosen platform.
- All agent endpoints reject revoked or expired device tokens regardless of network/IP address. Pairing rate limits remain in place as an additional defense.

The schema defines:

- Short-lived pairing challenges, stored as hashes rather than plaintext.
- Device identities for Windows and Android.
- Hashed device bearer tokens; raw tokens must only be returned once.
- Revocation timestamps and last-seen timestamps.
- A platform constraint that rejects unsupported agent types.

The SQL schema and rate-limit/upsert/one-time-claim statements were checked against in-memory SQLite. A valid Windows device insert succeeded, an unsupported platform insert was rejected, and a consumed challenge could not be replayed. GitHub Actions passed on 2026-11-01: 309 Python tests, frontend syntax/runtime checks, Chromium browser tests, and 2 isolated non-production Turso integration tests.

## Implemented API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/devices/pairing` | Authenticated website session bootstraps the one Android owner-mobile slot only (same-origin protected) |
| POST | `/api/device-agent/pairing` | Active owner-mobile bearer token approves a platform-restricted temporary/permanent device pairing code |
| POST | `/api/device-agent/claim` | Agent exchanges the code for a device identity and one-time token; trusted-client-IP 10-attempt/10-minute limit |
| GET | `/api/devices` | Authenticated owner lists active paired devices |
| DELETE | `/api/devices/{device_id}` | Same-origin authenticated owner revokes a paired device |
| POST | `/api/device-agent/heartbeat` | Agent proves possession of its bearer token and updates last-seen (10-second per-device throttle) |
| GET | `/api/device-agent/permissions` | Agent reads only its own capability grants using its bearer token |
| GET | `/api/devices/{device_id}/commands` | Owner views recent operation requests and their approval/execution status |
| POST | `/api/devices/{device_id}/commands` | Owner requests a structured allowlisted operation; it enters `pending_approval` |
| POST | `/api/devices/{device_id}/commands/{command_id}/approve` | Owner explicitly approves a still-valid request; current grant is rechecked 
| POST | `/api/devices/{device_id}/commands/{command_id}/cancel` | Owner cancels an unclaimed pending/queued request; claimed operations cannot be forcibly stopped |
| POST | `/api/device-agent/commands/claim` | Agent claims one approved command (feature-flagged off by default) |
| POST | `/api/device-agent/commands/{command_id}/ack` | Agent reports a bounded completion/failure result (feature-flagged off by default) |
| GET | `/api/devices/{device_id}/permissions` | Owner reads supported actions and current per-device grants |
| PUT | `/api/devices/{device_id}/permissions` | Same-origin owner updates explicit per-device capability grants; defaults remain disabled |

The owner website now includes a Devices view to create one-time pairing codes, list paired Windows/Android devices, show last-seen status, revoke access, manage per-device capability grants, request supported Windows operations, review recent requests, and explicitly approve pending operations. The server persists grants in `jarvis_device_permissions`; all capabilities default to disabled. A platform-scoped operation policy and unit tests define the initial approved Windows and Android operation sets. The policy validates structured operation names and arguments only; it does not execute commands or accept shell strings. Sensitive operations are marked for fresh owner confirmation.

## Security requirements before enabling agents

1. Pairing-code creation, command requests/approval, and device listing/revocation require the existing JARVIS server-side authenticated session. The owner mobile is a separate Android-only slot; at most one temporary and one permanent additional device can be active.
2. Pairing codes expire after five minutes and can be consumed once only.
3. Pairing codes and device tokens are stored only as keyed hashes.
4. Device tokens are high-entropy random values, shown once, and revocable by the owner.
5. Agent endpoints accept only the device's bearer token; never accept browser session cookies as agent identity.
6. Pairing-code claims are limited to 10 attempts per trusted client IP in a 10-minute window. Heartbeats are throttled atomically per device to one accepted request per 10 seconds.
7. Never expose arbitrary shell execution, executable paths, or unauthenticated remote-control actions. The relay and executor are separately gated by server flags, with an additional local Windows opt-in.
8. Every operation request enters `pending_approval`; a separate same-origin owner approval moves it to the queue. Capability grants are rechecked at approval and device claim. Requests expire after 120 seconds.
9. Windows execution is limited to a constrained local executor and requires three independent opt-ins: `JARVIS_ENABLE_REMOTE_EXECUTION=true` on the Windows device, `JARVIS_DEVICE_COMMAND_RELAY_ENABLED=true`, and `JARVIS_DEVICE_EXECUTOR_ENABLED=true` on the server. All default to false. Android currently pairs and syncs permissions only; it does not poll or execute remote commands. Production rollout remains blocked until physical-device E2E tests and security review pass.

## Remaining work

The pairing/list/revoke/heartbeat Flask routes and schema, owner device dashboard, and platform operation policy are implemented on this feature branch. The Windows agent has secure pairing/heartbeat bootstrap using Windows Credential Manager, synchronizes its own capability grants, and includes a gated command poll/execute/ack path backed by a constrained local executor. Remote execution requires three separate opt-ins and remains disabled by default. The website supports device listing, revocation, and per-device capability grants (all disabled by default). The Windows heartbeat endpoint now enforces an atomic per-device 10-second throttle (the agent's normal 60-second interval is unaffected). The Windows claim-lease recovery and owner cancellation milestones are implemented. Physical Windows/Android end-to-end tests remain pending. Android native pairing, foreground/background heartbeat and permission sync, and foreground-only opt-in read-only operations (`device.status`, `apps.list`) are integrated; physical-device validation remains pending. Arbitrary shell execution and unrestricted file access are explicitly out of scope. Production rollout remains blocked pending these items and security review. This branch is isolated; the live Render service and `main` branch remain unchanged.


## Progress snapshot (2026-11-01)

| Workstream | Status | Implemented |
| --- | --- | --- |
| Windows device agent | In progress | Secure pairing, Credential Manager token storage, throttled heartbeat, permission sync, opt-in command polling, and constrained local executor for status/list/three fixed app launches; remote execution remains off by default pending device tests |
| Android device agent | In progress | Native Kotlin pairing UI, AES-GCM token encryption with Android Keystore, foreground/background sync, and compile-time gated foreground read-only operations; physical-device tests pending |
| Website paired-device management | Initial implementation complete | Pairing code, paired-device list/status, revoke, per-device permission controls |
| Permission-based remote operations | In progress | Allowlist validation, persisted grants, separate owner approval, 120-second expiry, 90-second claim leases, stale-claim failure recovery, owner cancellation, and constrained Windows executor; remote execution remains default-off |
| Real-device end-to-end testing | Pending | No physical Windows/Android device test completed |

The pairing/heartbeat, Windows lease recovery/cancellation, and server-side module tests passed GitHub Actions on commit `ec997d268475ca58c98a8846b901ee995c6a0b88`. Android APK build validation is running on the latest native app commits; do not treat the APK as verified until its build workflow passes. Do not merge to `main` or deploy production until remote-operation security review and real-device tests pass.


### Latest incremental change

- Added a per-device heartbeat throttle table and atomic 10-second acceptance window.
- Heartbeat authentication now resolves the active device token before updating last-seen; invalid/revoked tokens remain rejected.
- Requests inside the throttle window receive HTTP 429 with a retry hint.
- Added route and SQLite schema tests for accepted, throttled, and window-reset heartbeat behavior.

- Added `GET /api/device-agent/permissions`; it authenticates the device bearer token and returns only that device's platform-scoped grants, with ungranted actions defaulting to false.
- Windows agent syncs its permission snapshot after each successful heartbeat; optional command execution requires all three feature flags.


## Command relay foundation (2026-11-01)

- Added `jarvis_device_commands` with explicit states, per-command expiry, owner approval timestamp, claim timestamp, and bounded result fields.
- Owner requests are validated with `validate_operation()` against the target platform allowlist and current device grant. Arbitrary shell commands and extra arguments are rejected.
- Every request starts as `pending_approval`; a separate authenticated same-origin owner action approves it. Approval checks expiry, device ownership/revocation, and the current capability grant again.
- Agent claim and acknowledgement routes require the paired device bearer token. Claim rechecks the current capability grant and atomically transitions a queued command to `claimed`; stale or revoked grants are cancelled.
- The relay endpoints are feature-flagged and remain disabled by default (`JARVIS_DEVICE_COMMAND_RELAY_ENABLED` and `JARVIS_DEVICE_EXECUTOR_ENABLED` default to false). The Windows agent now contains an opt-in poll/execute/ack loop, but all remote execution remains off by default. It requires the local `JARVIS_ENABLE_REMOTE_EXECUTION=true` plus both server flags `JARVIS_DEVICE_COMMAND_RELAY_ENABLED=true` and `JARVIS_DEVICE_EXECUTOR_ENABLED=true`. The local executor only supports device status, listing the fixed app allowlist, and launching the three fixed System32 apps; all other actions fail closed.
- Added route tests for allowlist validation, missing grants, explicit approval, and the default-off relay, plus SQLite schema tests for allowed command states.


## Current development checkpoint

The command relay and Windows agent protocol are implemented behind three independent opt-ins, all off by default. The local executor implements device status, an app-ID list, and launch of three fixed System32 apps with `shell=False`; unsupported actions fail closed. Do not enable the switches until real Windows device tests and security review pass. Lease expiry and cancellation protections are implemented and covered by CI tests.


- Added `agents/windows/executor.py`: local `device.status`, `apps.list`, and `apps.launch` for only `notepad`, `calculator`, and `paint`. It resolves fixed executables under System32, uses `shell=False`, and rejects arbitrary app IDs/extra arguments. All other actions fail closed.
- Added executor unit tests and CI byte-compilation. The agent's opt-in poll/execute/ack loop uses this constrained executor.

- The Windows agent can now optionally poll one approved command, validate its expiry, refresh the capability snapshot immediately before execution, execute only through the constrained local executor, and acknowledge a bounded result. Local and server feature flags default off. Added protocol tests for disabled mode, expiry, permission recheck, execution, and acknowledgement.


### Latest verification

- Windows agent protocol tests cover local opt-in, server opt-in, command expiry, lease expiry, capability refresh, safe execution, and acknowledgement.
- Full server/frontend/browser/Turso CI passed on `ec997d268475ca58c98a8846b901ee995c6a0b88`.
- Physical Windows/Android end-to-end tests have not yet been performed. Keep all three execution flags disabled until a real Windows device test and security review are complete.

- Added a per-device Operations panel to the website. For Windows, it exposes only `device.status`, `apps.list`, and `apps.launch` (with a fixed Notepad/Calculator/Paint app selector), and only when the corresponding capability is granted. Each request is listed with its status and requires a separate Approve action before it can be claimed. Unclaimed requests can also be cancelled.

- Website Operations panel now allows the owner to request `device.status`, `apps.list`, or an allowlisted `apps.launch` on Windows, review recent command status, and explicitly approve a pending request. Server-side `GET /api/devices/{device_id}/commands` returns the owner's recent command history. The Android native app now has a separate pairing and agent-status overlay.


## Command lease recovery and cancellation

- Each successful agent claim receives a 90-second server-side lease, persisted in `claim_lease_expires_at`.
- The Windows agent refuses commands with missing/expired leases and also checks the command's own expiry.
- Acknowledgements are accepted only while both the command expiry and claim lease are still valid.
- If a device agent disappears after claiming, the next authenticated poll marks the stale claim `failed` with `claim_lease_expired`. It is deliberately **not re-queued**: an app launch might have happened immediately before a crash, so automatic replay could launch it twice.
- Owners can cancel requests while they are awaiting approval or queued. Once a device has claimed a command, the UI/API reports that cancellation cannot guarantee stopping an operation already in progress.
- Existing databases are migrated additively with `ALTER TABLE ... ADD COLUMN`; no device or command history is dropped.
- Tests cover lease schema persistence, stale lease recovery, Windows-side lease rejection, owner cancellation, and rejection of cancellation after claim.

This improves stuck-command recovery and avoids unsafe automatic retries. It does not replace physical-device tests or a security review. Keep all three remote-execution feature switches off until those checks are complete.


## Android native agent (development branch)

- Integrated the Kotlin/Compose Android client without merging the diverged `android-native-app` branch.
- Removed the hardcoded production Render URL. The default debug backend is the Android emulator's local Flask host (`http://10.0.2.2:5000`); an explicit HTTPS development host can be supplied with `-PjarvisBaseUrl=...`. HTTP cleartext is enabled only in the debug manifest.
- Added an 8-digit pairing dialog that calls the existing Android pairing endpoint.
- Device bearer token is encrypted with AES-GCM using a non-exportable Android Keystore key; token values are never logged.
- While the app is foregrounded, the agent sends a 60-second heartbeat and synchronizes only its own capability grants. It stops polling when the Activity pauses.
- Android remote command polling, local operation execution, persistent background service, and physical-device tests remain pending. Android permissions currently default off.


## Android background sync

- Added a WorkManager periodic worker with a network-connected constraint.
- Periodic interval is Android's 15-minute minimum. Doze, battery optimisation, connectivity, and OS scheduling can defer runs; this is not a real-time or always-on agent.
- The existing foreground sync remains 60 seconds while the Activity is resumed.
- The worker only sends authenticated heartbeat and fetches the paired device's own permission snapshot. It does not poll for commands or execute operations.
- If the stored credential is revoked (HTTP 401), the Android credential store clears it; the next worker run exits without authenticated work until the device is paired again.


## Android operation safety boundary

- Website Operations supports Android `device.status` and `apps.list` only; both still require an explicit owner approval and an enabled per-device grant.
- Android command polling is foreground-only. The periodic WorkManager worker never polls commands.
- The APK's local execution opt-in defaults to false. A controlled development build must explicitly set `-PjarvisAndroidRemoteExecution=true`; server relay/executor feature flags must also be enabled separately.
- The Android executor rechecks the permission snapshot immediately before acting, validates command ID, expiry, 90-second lease, and empty structured arguments, and acknowledges bounded results.
- The only Android operations implemented are read-only device metadata and visible launcher-app names. No app launching, shell execution, file access, notifications, contacts, media controls, volume changes, or power actions are remotely executed.


## AI provider configuration

The chat route supports Groq and Google Gemini. Set `AI_PROVIDER=groq` (default) or `AI_PROVIDER=gemini` to select the provider. Configure the matching `GROQ_API_KEY` or `GEMINI_API_KEY`; Gemini defaults to the stable `gemini-3.8-flash` model and can be changed with `GEMINI_MODEL`. Provider credentials remain server-side. Both providers use the existing daily request/token reservation and usage accounting. The dashboard reports the selected provider and key readiness without exposing secret values.
