# JARVIS Device Security Review

Branch: `feature/universal-device-control`

Scope: owner-approved pairing, device sessions and authorization, bearer-token lifecycle, replay resistance, CSRF/origin validation, revoked-device handling, and Windows background connectivity.

## Review status

This is a source-code review, not a penetration test. Runtime route tests and CI verification are now passing for the current development commit; physical Windows-device testing remains required. No production deployment or main-branch change is authorized by this document.

| Area | Source evidence | Status | Follow-up |
|---|---|---|---|
| Owner-approved pairing | `/api/devices/pairing`, `/api/device-agent/pairing`, `/api/device-agent/claim` | Implemented; runtime verification pending | Verify bootstrap is possible only after PIN login and later approvals require the active Android owner token. |
| Session authorization | Device owner, platform, revocation and session-expiry predicates on device routes | Implemented; test coverage to verify | Exercise cross-owner IDs, wrong-platform codes, expired sessions and revoked devices. |
| Token expiry | `jarvis_devices.session_expires_at` is checked, but permanent and owner sessions may have no expiry | Gap | Add a separate credential expiry/rotation lifecycle without silently changing existing sessions. |
| Pairing replay | Pairing challenge is deleted atomically on successful claim; claim rate-limited | Implemented in source; concurrency test pending | Verify simultaneous claims cannot reuse a code and only one device wins a session slot. |
| Command replay | Command expiry, single transition to claimed, lease expiry is terminal, ack requires claimed state | Implemented in source; concurrency test pending | Verify duplicate claim/ack, stale lease and duplicate command IDs are rejected. |
| CSRF | Session-bound random token checked with constant-time comparison on POST/PUT/PATCH/DELETE; strict same-origin Origin and Fetch-Metadata checks retained; bearer-only device-agent routes exempt | Implemented; unit and Flask integration tests PASS in CI | Continue physical Android WebView Origin validation; retain negative tests for missing/mismatched tokens and cross-origin requests.
| Unauthorized device blocking | Bearer token is HMAC-hashed; lookup requires active, unrevoked, unexpired device | Implemented in source; runtime test pending | Verify malformed, unknown, revoked and expired tokens all fail closed. |
| Background connection | Windows agent requires HTTPS except localhost, stores token in Windows Credential Manager, disables redirects, uses bounded reconnect backoff | Source and unit-test coverage added; tests not yet executed in the repository environment; physical test pending | Verify TLS failure, redirect rejection, 401 stop/re-pair behavior, credential-store failure and reconnect recovery. |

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
5. CSRF: missing/mismatched/valid session token, missing Origin, cross-origin Origin, cross-site Fetch Metadata, same-origin browser mutation, PIN-reset token refresh, and bearer-only device-agent exemption.
6. Background agent: HTTPS enforcement, redirect refusal, Windows Credential Manager unavailable, transient network backoff, server 401 and successful reconnect. Windows URL, redirect, opt-in and backoff unit tests are present in `tests/test_windows_agent_security.py`; execution and CI status remain unverified.
7. Verify command execution remains disabled when either server-side execution flag is false, even if a device requests polling.

## Android client review findings

Source inspected:
- `android/app/src/main/java/com/jarvis/assistant/JarvisAndroidDeviceAgent.kt`
- `android/app/src/main/java/com/jarvis/assistant/JarvisDeviceSyncWorker.kt`
- `android/app/src/main/java/com/jarvis/assistant/MainActivity.kt`
- `android/app/src/main/AndroidManifest.xml`

Verified safeguards:
- Device token is encrypted with AES-GCM using a non-exportable Android Keystore key; encrypted preferences are committed synchronously.
- OkHttp redirects and SSL redirects are disabled, preventing bearer credentials from being forwarded to a redirected host.
- HTTP 401 clears the local Android device credential and requires pairing again; the app does not attempt automatic token rotation.
- WebView navigation and native message bridge are restricted to the configured origin; third-party cookies, file access, content access, and mixed content are disabled.
- WebView microphone permission is granted only for the configured origin and only when Android microphone permission is already granted; stale permission requests are denied on release/pause.
- WebView resources and message listener are cleaned up on release and Activity destruction; background agent loop is cancelled on pause/destroy.
- The one-hour Android resume check reloads the WebView after the Activity has been paused for at least one hour. It is not, by itself, proof of a foreground user-idle timer; server-side browser session expiry remains the authoritative PIN reauthentication control.

Remaining gaps:
- Android owner-device token has no independent credential expiry or automatic rotation/recovery flow. Since the owner mobile is the authority for approving further devices, recovery after owner-token loss must be designed before enforcing credential expiry.
- Keystore invalidation/corrupt ciphertext currently clears local credentials and returns the device to an unpaired state; verify owner-mobile recovery is possible without an unsafe bypass.
- Add runtime tests for 401 credential clearing, redirect refusal, encrypted-store failure/key invalidation, background worker retry behavior, and actual PIN reauthentication after one hour of inactivity while the app remains foregrounded.
- Physical Android device testing is still required for lifecycle, microphone permission, Doze/WorkManager, Keystore restore/invalidation, and PIN reauthentication.

An Android origin-policy unit-test file has been added at `android/app/src/test/java/com/jarvis/assistant/JarvisOriginPolicyTest.kt`. It covers same-origin paths/default HTTPS port and rejects scheme, host, port, lookalike-host, user-info, null, blank, and malformed URLs. The test has not yet been executed and CI is not verified.

## Browser session inactivity timeout

The server-side browser session uses a strict one-hour inactivity window. Normal authenticated requests update `last_activity` and extend the session expiry by one hour. At the exact 60-minute idle boundary the session is invalid; the browser must return to the PIN login page.

The `POST /api/automation/due` background reminder poll is explicitly excluded from activity refresh. Its periodic 30-second polling therefore cannot keep an unattended browser session alive. PIN reset also increments the authentication epoch and revokes existing server sessions.

Regression coverage is in `tests/test_session_idle_timeout.py`:
- valid one second before the 60-minute boundary;
- invalid exactly at and after the boundary;
- absolute expiry and explicit revocation;
- background automation polling does not update `last_activity`.

The voice-mode smoke suite now also verifies that a redirected chat request returns the user to `/login`. Device Control and Voice Output handle both HTTP 401 and followed redirects by navigating to the PIN page. Their script cache keys were refreshed to ensure clients receive the new behavior.

## Browser CSRF route inventory

A route inventory of `app.py` shows `_same_origin_device_request()` is applied to the following browser mutation routes:
- `POST /api/devices/pairing`
- `DELETE /api/devices/<device_id>`
- `PUT /api/devices/<device_id>/permissions`
- `POST /api/devices/<device_id>/commands`
- `POST /api/devices/<device_id>/commands/<command_id>/approve`
- `POST /api/devices/<device_id>/commands/<command_id>/cancel`
- `POST /api/email/send`

The same explicit Origin/Fetch-Metadata check was not present in the route bodies inspected for these other cookie-session mutations:
- `POST /chat`
- `POST /api/voice/speak`
- `POST /api/dashboard/memories` and `DELETE /api/dashboard/memories`
- `POST /api/automation/tasks`
- `POST /api/automation/due` (authenticated request that claims due automation tasks)
- `PATCH /api/automation/tasks/<task_id>`
- `POST /api/automation/push/subscriptions` and `DELETE /api/automation/push/subscriptions`
- Authentication flow mutations: `POST /auth/login`, `POST /auth/logout`, `POST /auth/forgot`, `POST /auth/verify-otp`, and `POST /auth/reset-pin`.

This inventory is a source-review finding, not a demonstrated exploit. A session-bound CSRF token has since been added to the browser mutation path; the route inventory remains useful for confirming coverage. Keep strict Origin validation as defense in depth. Device-agent routes authenticated only by Authorization Bearer are not cookie-session CSRF endpoints and are exempt from the browser-session token middleware.

## Session CSRF implementation notes

The development branch now creates a random 256-bit session-bound CSRF token and exposes it only through a meta tag on the login and authenticated dashboard pages. Browser mutation requests send it in the `X-JARVIS-CSRF` header. The server validates it with `hmac.compare_digest` and additionally requires the existing strict same-origin Origin/Fetch-Metadata policy for all non-agent POST/PUT/PATCH/DELETE requests.

The middleware exempts only `/api/device-agent/` routes because those endpoints authenticate with device bearer credentials rather than the browser cookie session. Device dashboard routes remain protected by both the CSRF token and their existing route-level same-origin checks.

The login page receives an anonymous-session token; successful PIN login rotates it after clearing the anonymous session. Successful PIN reset clears the session and the frontend reloads `/login` to obtain a fresh token. First-party dashboard, device, voice, and login scripts now attach the token. Unit tests in `tests/test_csrf.py` cover matching, mismatched, missing, empty, non-string, and non-ASCII token values, plus unsafe-method scope, bearer-agent exemption, and same-origin validation. Flask route tests verify that missing or mismatched tokens are rejected and valid same-origin login requests reach normal authentication validation. The full module suite, Chromium browser tests, dependency audit, and isolated Turso integration tests passed in GitHub Actions; physical Android WebView Origin behavior remains unverified.

## Latest CI verification

On development commit `210bd00362f25d014441cde3a31fcee45f9bf353`:
- JARVIS Module Tests: PASS, including frontend syntax/smoke tests, Chromium browser tests, Python module tests, dependency audit, and isolated Turso integration tests.
- JARVIS Android CI: PASS, including Android unit tests and debug APK build/upload.
- These are automated CI results only. Physical Android and Windows device testing has not been completed. No main-branch merge or live Render deployment was performed.

## Latest CI verification

Development commit `1adc711d27980f4909e1e6a58fd8b86c38b2c117`:
- JARVIS Module Tests: PASS, including Python unit/integration tests, CSRF and one-hour idle-timeout regression tests, frontend smoke tests, Chromium browser tests, dependency audit, and isolated Turso integration tests.
- JARVIS Android CI: PASS, including Android unit tests and debug APK build/upload.
- These automated checks do not replace physical Android/Windows device testing. No main-branch merge or live Render deployment was performed.

## Current review conclusion

The code already has useful safeguards: one-time hashed pairing challenges, pairing rate limits, owner-bound device records, revocation checks, per-device permission grants, command approval states, command expiry/leases, no-store responses, HTTPS enforcement in the Windows agent, and protected credential storage.

The highest-priority design gap remains the absence of an independent credential expiry/rotation policy for permanent/owner device credentials. Session-bound CSRF tokens are now implemented on the development branch, but still require runtime and CI verification. These are review findings, not claims that an exploit has been demonstrated.

## Release gate

Do not merge this work to `main` or deploy it to the live Render service until automated CI, the required negative/concurrency tests, the backend security review, and physical Windows-device testing are all verified PASS.

## Token lifecycle implementation constraints

The credential-expiry change must be coordinated across the server and both device clients. The current Android agent clears its locally stored credential on HTTP 401 and stores the token encrypted with Android Keystore; the Windows agent treats HTTP 401 as a re-pair-required condition and stores the token in Windows Credential Manager. Neither client currently performs token rotation.

A safe implementation must therefore:

1. Add a credential-expiry field distinct from `session_expires_at`. Session expiry controls the owner's granted access duration; credential expiry controls the lifetime of the bearer secret. These must not be conflated.
2. Add a server-side rotation operation authenticated by the current device credential, with atomic compare-and-swap semantics so concurrent rotation requests cannot overwrite a newer credential.
3. Define a bounded overlap/recovery behavior for a lost rotation response. A rotation must not strand the owner Android device merely because the response was lost after the database commit.
4. Update Android Keystore and Windows Credential Manager clients to persist the replacement token before discarding the prior token, and test storage failures and process interruption.
5. Return no raw token except in the one-time rotation response; continue storing only keyed hashes server-side.
6. Apply expiry and revocation checks consistently to every bearer-authenticated route, including owner-mobile pairing, heartbeat, permissions, command claim, and acknowledgement.
7. Preserve existing paired devices during the additive migration. Do not silently set an expiry that invalidates current owner access before the coordinated client update and recovery path are deployed.

## Implementation decision

Do not add a database-only expiry column or expire existing permanent/owner tokens as a standalone change. That would create a partial lifecycle: clients cannot renew, and expiry of the owner mobile could remove the only approval path for additional devices. Implement the server migration, rotation/recovery protocol, Android client, Windows client, and negative/concurrency tests as one coordinated development-branch change. Keep production and `main` untouched throughout.
