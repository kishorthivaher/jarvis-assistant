# JARVIS Universal Device Control

Development branch: `feature/universal-device-control`

## Current stage: pairing, owner dashboard, per-device grants, and Windows pairing/heartbeat bootstrap implemented; remote operations and Android agent pending

The additive schema is created by `init_db()` and documented in `schema.sql`. It defines:

- Short-lived pairing challenges, stored as hashes rather than plaintext.
- Device identities for Windows and Android.
- Hashed device bearer tokens; raw tokens must only be returned once.
- Revocation timestamps and last-seen timestamps.
- A platform constraint that rejects unsupported agent types.

The SQL schema and rate-limit/upsert/one-time-claim statements were checked against in-memory SQLite. A valid Windows device insert succeeded, an unsupported platform insert was rejected, and a consumed challenge could not be replayed. GitHub Actions passed on 2026-11-01: 309 Python tests, frontend syntax/runtime checks, Chromium browser tests, and 2 isolated non-production Turso integration tests.

## Implemented API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/devices/pairing` | Authenticated owner creates a 5-minute one-time pairing code (same-origin protected) |
| POST | `/api/device-agent/claim` | Agent exchanges the code for a device identity and one-time token; trusted-client-IP 10-attempt/10-minute limit |
| GET | `/api/devices` | Authenticated owner lists active paired devices |
| DELETE | `/api/devices/{device_id}` | Same-origin authenticated owner revokes a paired device |
| POST | `/api/device-agent/heartbeat` | Agent proves possession of its bearer token and updates last-seen |
| GET | `/api/devices/{device_id}/permissions` | Owner reads supported actions and current per-device grants |
| PUT | `/api/devices/{device_id}/permissions` | Same-origin owner updates explicit per-device capability grants; defaults remain disabled |

The owner website now includes a Devices view to create one-time pairing codes, list paired Windows/Android devices, show last-seen status, revoke access, and manage per-device capability grants. The server persists grants in `jarvis_device_permissions`; all capabilities default to disabled. A platform-scoped operation policy and unit tests define the initial approved Windows and Android operation sets. The policy validates structured operation names and arguments only; it does not execute commands or accept shell strings. Sensitive operations are marked for fresh owner confirmation.\n\n## Security requirements before enabling agents

1. Pairing-code creation and device listing/revocation require the existing JARVIS server-side authenticated session.
2. Pairing codes expire after five minutes and can be consumed once only.
3. Pairing codes and device tokens are stored only as keyed hashes.
4. Device tokens are high-entropy random values, shown once, and revocable by the owner.
5. Agent endpoints accept only the device's bearer token; never accept browser session cookies as agent identity.
6. Pairing-code claims are limited to 10 attempts per trusted client IP in a 10-minute window. Heartbeat rate limiting remains a pre-production requirement.
7. Do not expose arbitrary shell execution, generic command queues, or unauthenticated remote-control actions.
8. Destructive actions require a separate owner confirmation flow and an auditable record.
9. Production rollout remains blocked until device-agent end-to-end tests, heartbeat rate limiting, and a security review pass.

## Remaining work

The pairing/list/revoke/heartbeat Flask routes and schema, owner device dashboard, and platform operation policy are implemented on this feature branch. The Windows agent has a secure pairing/heartbeat bootstrap using Windows Credential Manager and synchronizes its own capability grants after each heartbeat; it does not execute remote actions yet. The website supports device listing, revocation, and per-device capability grants (all disabled by default). The Windows heartbeat endpoint now enforces an atomic per-device 10-second throttle (the agent's normal 60-second interval is unaffected). The next Windows milestone is an authenticated, expiring command relay with one-time claim/acknowledgement, agent-side permission checks, and explicit owner confirmation for sensitive actions. The Android native agent, real operation executors, fresh owner-confirmation workflow, and real-device end-to-end tests remain pending. Arbitrary shell execution and unrestricted file access are explicitly out of scope. Production rollout remains blocked pending these items and security review. This branch is isolated; the live Render service and `main` branch remain unchanged.


## Progress snapshot (2026-11-01)

| Workstream | Status | Implemented |
| --- | --- | --- |
| Windows device agent | In progress | Secure one-time pairing, Windows Credential Manager token storage, 60-second authenticated heartbeat with server-side per-device throttling; no remote execution |
| Android device agent | Pending | Existing native project has not yet been safely integrated into this branch |
| Website paired-device management | Initial implementation complete | Pairing code, paired-device list/status, revoke, per-device permission controls |
| Permission-based remote operations | Foundation complete | Platform allowlists, strict structured-argument validation, persisted grants defaulting off, sensitive-action confirmation labels; no relay/execution yet |
| Real-device end-to-end testing | Pending | No physical Windows/Android device test completed |

Latest verified development commit before this snapshot: `192272b5ee4cc60af8f73a30d07ea7ddfab29f1c`. Latest CI run for that commit passed. Do not merge to `main` or deploy production until remote-operation security review and real-device tests pass.


### Latest incremental change

- Added a per-device heartbeat throttle table and atomic 10-second acceptance window.
- Heartbeat authentication now resolves the active device token before updating last-seen; invalid/revoked tokens remain rejected.
- Requests inside the throttle window receive HTTP 429 with a retry hint.
- Added route and SQLite schema tests for accepted, throttled, and window-reset heartbeat behavior.

- Added `GET /api/device-agent/permissions`; it authenticates the device bearer token and returns only that device's platform-scoped grants, with ungranted actions defaulting to false.
- Windows agent now syncs the permission snapshot after each successful heartbeat and explicitly reports that remote execution remains disabled.
