# JARVIS Universal Device Control

Development branch: `feature/universal-device-control`

## Current stage: secure pairing API and owner dashboard implemented; agent runtime pending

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

The pairing/list/revoke/heartbeat Flask routes and schema, owner device dashboard, and platform operation policy are implemented on this feature branch. The Windows agent now has a secure pairing/heartbeat bootstrap using Windows Credential Manager; it does not execute remote actions yet. The Android agent application, heartbeat rate limiting, authenticated command relay, agent-side permission enforcement, fresh owner-confirmation workflow, actual operation executors, and real-device end-to-end tests remain unimplemented. Arbitrary shell execution and unrestricted file access are explicitly out of scope. Production rollout remains blocked pending these items and security review. This branch is isolated; the live Render service and `main` branch remain unchanged.
