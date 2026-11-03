# JARVIS Device Security Review

Branch: `feature/universal-device-control`

Scope: owner-approved pairing, device sessions and authorization, bearer-token lifecycle, replay resistance, CSRF/origin validation, revoked-device handling, and Windows background connectivity.

## Review status

This is a source-code review, not a penetration test. Runtime tests, CI verification, and physical Windows-device testing remain required. No production deployment or main-branch change is authorized by this document.

| Area | Source evidence | Status | Follow-up |
|---|---|---|---|
| Owner-approved pairing | `/api/devices/pairing`, `/api/device-agent/pairing`, `/api/device-agent/claim` | Implemented; runtime verification pending | Verify bootstrap is possible only after PIN login and later approvals require the active Android owner token. |
| Session authorization | Device owner, platform, revocation and session-expiry predicates on device routes | Implemented; test coverage to verify | Exercise cross-owner IDs, wrong-platform codes, expired sessions and revoked devices. |
| Token expiry | `jarvis_devices.session_expires_at` is checked, but permanent and owner sessions may have no expiry | Gap | Add a separate credential expiry/rotation lifecycle without silently changing existing sessions. |
| Pairing replay | Pairing challenge is deleted atomically on successful claim; claim rate-limited | Implemented in source; concurrency test pending | Verify simultaneous claims cannot reuse a code and only one device wins a session slot. |
| Command replay | Command expiry, single transition to claimed, lease expiry is terminal, ack requires claimed state | Implemented in source; concurrency test pending | Verify duplicate claim/ack, stale lease and duplicate command IDs are rejected. |
| CSRF | Mutating browser device endpoints require same-origin Origin and reject cross-site Fetch Metadata | Partial | Add explicit CSRF token protection for authenticated browser mutations; retain strict Origin validation. |
| Unauthorized device blocking | Bearer token is HMAC-hashed; lookup requires active, unrevoked, unexpired device | Implemented in source; runtime test pending | Verify malformed, unknown, revoked and expired tokens all fail closed. |
| Background connection | Windows agent requires HTTPS except localhost, stores token in Windows Credential Manager, disables redirects, uses bounded reconnect backoff | Implemented in source; physical test pending | Test TLS failure, redirect rejection, 401 stop/re-pair behavior, credential-store failure and reconnect recovery. |

## Important security boundary

Remote execution remains disabled by default. Keep all of the following disabled in every environment until a separately approved security and physical-device test plan passes:

- `JARVIS_ENABLE_REMOTE_EXECUTION`
- `JARVIS_DEVICE_COMMAND_RELAY_ENABLED`
- `JARVIS_DEVICE_EXECUTOR_ENABLED`

Do not use production database credentials for development testing.

## Required automated tests

1. Pairing challenge: wrong platform, expired code, reused code, attempt limit, rate limit, concurrent claim and occupied-slot race.
2. Authorization: wrong owner, wrong platform, revoked device, expired temporary session, missing bearer token, malformed bearer token.
3. Token lifecycle: permanent/owner credential expiry, rotation, revocation and old-token rejection.
4. Replay: repeated command claim, duplicate acknowledgement, expired command, expired lease and concurrent claim.
5. CSRF: missing Origin, cross-origin Origin, cross-site Fetch Metadata, same-origin request and malformed Origin.
6. Background agent: HTTPS enforcement, redirect refusal, Windows Credential Manager unavailable, transient network backoff, server 401 and successful reconnect.
7. Verify command execution remains disabled when either server-side execution flag is false, even if a device requests polling.

## Current review conclusion

The code already has useful safeguards: one-time hashed pairing challenges, pairing rate limits, owner-bound device records, revocation checks, per-device permission grants, command approval states, command expiry/leases, no-store responses, HTTPS enforcement in the Windows agent, and protected credential storage.

The highest-priority design gap is that permanent/owner device credentials do not have an independent credential expiry/rotation policy. CSRF protection is currently Origin/Fetch-Metadata based rather than token based. These are review findings, not claims that an exploit has been demonstrated.

## Release gate

Do not merge this work to `main` or deploy it to the live Render service until automated CI, the required negative/concurrency tests, the backend security review, and physical Windows-device testing are all verified PASS.
