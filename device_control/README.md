# JARVIS Universal Device Control

Development branch: `feature/universal-device-control`

## Current stage: secure pairing API implemented (agent runtime pending)

The additive schema is created by `init_db()` and documented in `schema.sql`. It defines:

- Short-lived pairing challenges, stored as hashes rather than plaintext.
- Device identities for Windows and Android.
- Hashed device bearer tokens; raw tokens must only be returned once.
- Revocation timestamps and last-seen timestamps.
- A platform constraint that rejects unsupported agent types.

The SQL schema and rate-limit/upsert/one-time-claim statements were checked against in-memory SQLite. A valid Windows device insert succeeded, an unsupported platform insert was rejected, and a consumed challenge could not be replayed.

## Implemented API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/devices/pairing` | Authenticated owner creates a 5-minute one-time pairing code (same-origin protected) |
| POST | `/api/device-agent/claim` | Agent exchanges the code for a device identity and one-time token; trusted-client-IP 10-attempt/10-minute limit |
| GET | `/api/devices` | Authenticated owner lists active paired devices |
| DELETE | `/api/devices/{device_id}` | Same-origin authenticated owner revokes a paired device |
| POST | `/api/device-agent/heartbeat` | Agent proves possession of its bearer token and updates last-seen |

## Security requirements before enabling agents

1. Pairing-code creation and device listing/revocation require the existing JARVIS server-side authenticated session.
2. Pairing codes expire after five minutes and can be consumed once only.
3. Pairing codes and device tokens are stored only as keyed hashes.
4. Device tokens are high-entropy random values, shown once, and revocable by the owner.
5. Agent endpoints accept only the device's bearer token; never accept browser session cookies as agent identity.
6. Apply rate limits to pairing attempts and heartbeat requests.
7. Do not expose arbitrary shell execution, generic command queues, or unauthenticated remote-control actions.
8. Destructive actions require a separate owner confirmation flow and an auditable record.
9. Production rollout remains blocked until integration and security tests pass.

## Not implemented yet

The Flask routes, device agents, cloud relay, browser automation, file operations, and Android app are not yet implemented. This branch is isolated; the live Render service and `main` branch remain unchanged.
