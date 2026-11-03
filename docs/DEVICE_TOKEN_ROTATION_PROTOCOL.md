# JARVIS Device Token Rotation Protocol

Status: implemented on the development branch `feature/universal-device-control`; not deployed to the live Render service. New pairings receive a 90-day credential expiry, ordinary device-agent requests enforce that expiry, and the two-phase rotation endpoints are wired to Android Keystore and Windows Credential Manager staged storage. Legacy rows with a NULL expiry remain accepted by the server while clients attempt first-use rotation. Development-branch CI currently passes for the latest commit. Production rollout remains blocked until isolated non-production Turso concurrency tests, owner-recovery checks, and physical Android/Windows device tests are verified together.

Branch: `feature/universal-device-control`

## Goals

- Give device bearer credentials a finite lifetime without stranding an owner Android device or a paired Windows PC.
- Keep raw bearer credentials out of the database and logs.
- Make rotation safe across lost HTTP responses, app crashes, and secure-storage failures.
- Keep device-session expiry separate from bearer-credential expiry.
- Preserve all existing paired devices until the server and both clients support the complete protocol.

## Protocol: two-phase, retry-stable rotation

Use two bearer-authenticated endpoints under `/api/device-agent/`:

1. `POST /api/device-agent/credential/rotation/begin`
   - Authenticated with the currently active device token.
   - Body contains a client-generated random `rotation_nonce` (base64url, at least 128 bits; 32 random bytes recommended).
   - Server derives a replacement token deterministically from the server secret, device ID, current token hash, and nonce.
   - Server atomically stores the nonce hash, replacement token hash, and a short pending deadline (15 minutes), conditional on the old token hash still being current and the device remaining active.
   - The raw replacement token is returned only in this response.
   - Repeating the same request with the same old token and nonce before the deadline returns the same replacement token. A different nonce while a live rotation is pending receives HTTP 409; the client must retry with its persisted nonce.
   - The old token remains the active token and continues to work for normal device requests until confirmation.

2. `POST /api/device-agent/credential/rotation/confirm`
   - Authenticated with the replacement token.
   - Server atomically promotes the pending hash to `token_hash`, sets `credential_expires_at`, and clears pending rotation fields.
   - A repeated confirm with the now-current token returns success idempotently, allowing recovery if the first confirmation response was lost.
   - The replacement token is not accepted for ordinary device operations until promotion succeeds.

The confirm endpoint must not require the old token. This ensures a client that has durably saved the replacement credential can complete promotion even if the old credential is no longer available.

## Database fields (additive migration)

Add nullable fields to `jarvis_devices`:

- `credential_expires_at`: independent bearer credential expiry timestamp.
- `pending_rotation_nonce_hash`: keyed hash of the client nonce.
- `pending_rotation_token_hash`: keyed hash of the derived replacement token.
- `pending_rotation_expires_at`: pending rotation deadline.

Do not store the raw nonce or raw token. Use the existing domain-separated HMAC token hash for credential hashes and a separate HMAC domain for nonce hashes.

All writes must use a single conditional SQL statement with `RETURNING` so the update is atomic in Turso. The begin statement must compare the old `token_hash`, `device_id`, `revoked_at IS NULL`, session validity, credential validity/grace, and pending nonce state. The confirm statement must compare the pending token hash and pending deadline. Never use a read-then-write sequence as the only concurrency guard.

## Lost-response and crash recovery

Clients must persist the rotation nonce before sending the begin request. After receiving the replacement token, they must persist it in secure storage before sending confirm.

- Lost begin response: retry begin with the same old token and persisted nonce; the server deterministically returns the same replacement.
- Secure-storage failure: do not confirm. Keep using the old token; retry after storage is healthy.
- App/process crash after saving replacement but before confirm: retry confirm using the saved replacement token.
- Lost confirm response: retry confirm using the replacement token; the server recognizes it as already current and returns success.
- Pending rotation expires: the still-active old token may begin a new rotation with a new nonce.
- Concurrent begin attempts with different nonces: only the first live pending nonce is accepted; the other receives 409.
- Revoked device: all begin and confirm attempts fail closed.

The Android credential store and Windows Credential Manager must support a staged record containing the current token, pending nonce, and pending replacement token. Do not overwrite/delete the current token before the replacement is durably stored and confirmed.

## Expiry policy

- Initial target credential TTL: 90 days.
- Start rotation when 14 days or less remain.
- A short rotation-only grace period may be considered for devices that were offline at expiry; expired credentials must not regain ordinary API access during grace.
- `session_expires_at` remains the authorization/session deadline. `credential_expires_at` is only the bearer-secret lifetime. A temporary device session can therefore end before its credential expires.
- Existing rows with `credential_expires_at IS NULL` remain valid during migration. Do not backfill an expiry onto existing owner or permanent devices until both Android and Windows clients can rotate and the owner-device recovery path is verified.
- This development branch currently enforces expiry for newly paired devices and ordinary device-agent requests. Do not enable the equivalent production rollout until the coordinated Android/Windows client release and owner-recovery plan are deployed.

## Client rollout requirements

### Android
- Persist nonce before begin using the encrypted Android Keystore-backed credential store.
- Save the pending replacement token before confirm.
- Keep the old token until confirm returns success.
- Handle HTTP 409 by retrying with the saved nonce; handle storage failure without confirming.
- On process restart, resume any pending rotation before normal heartbeat/permission sync.
- Preserve owner-device recovery through PIN login and owner-device re-pairing if the token is revoked or irrecoverably lost.

### Windows
- Persist nonce, pending token, and current token in Windows Credential Manager.
- Verify every write by reading it back before confirm.
- Keep the old token until confirm succeeds; resume pending rotation after restart.
- Treat 401 from ordinary APIs as re-pair-required, but do not delete credentials merely because a transient rotation response was lost.

## Required tests before enabling expiry

1. First rotation, same-nonce retry, and deterministic replacement equality.
2. Different nonce while pending, expired pending nonce, and concurrent begin race.
3. Confirm success, duplicate confirm, lost confirm response, and confirm with wrong token.
4. Old token remains valid before confirm and is rejected after confirm.
5. Pending token is rejected by ordinary routes before confirm.
6. Revoked device and expired session cannot begin or confirm rotation.
7. Expired credential cannot access ordinary routes; any grace applies only to rotation.
8. Database update failure, process interruption, and secure-storage failure at every client stage.
9. Android Keystore invalidation/restore and Windows Credential Manager unavailability.
10. Owner Android recovery if its credential expires, is revoked, or secure storage is lost.

## Rollout gate

Do not enforce credential expiry or deploy this protocol to the live Render service until the server migration, Android client, Windows client, recovery path, concurrency tests, and physical-device tests all pass on the development environment. Keep all remote-execution flags disabled throughout.
