# JARVIS Owner Mobile and Device Approval Policy

Status: approved product/security requirements; implementation pending.

Branch: `feature/universal-device-control`

## User-approved policy

The user's own Android phone is the single protected Owner Mobile. No website session, browser, Windows laptop, or other paired device may approve, reject, revoke, replace, reset, or otherwise modify the Owner Mobile. The Owner Mobile is the sole authority for approving or rejecting access requests from every other device, including browser/website sessions.

A laptop is not a permanent/trusted owner device. Windows/laptop access must be temporary by default and must not offer a permanent session option in the normal approval UI. The Owner Mobile chooses the temporary duration when approving a laptop. A later laptop login requires a fresh approval after its temporary session ends or is revoked.

## Owner identity: cryptographic proof, not network identifiers

Do not identify the Owner Mobile by IP address, SIM, IMEI, MAC address, user-agent, device name, or a client-supplied device ID. These are mutable, unavailable, spoofable, or privacy-restricted.

Use an asymmetric key pair generated inside Android Keystore:
- Generate an EC P-256 signing key pair (Android Keystore; StrongBox when available, otherwise hardware-backed TEE when available).
- The private key must be non-exportable and must never leave the phone.
- Register the public key during a one-time, tightly controlled Owner Mobile bootstrap.
- The server stores the public key, key algorithm, key identifier, enrollment time, and hardware-backed/attestation evidence when available.
- For privileged Owner actions, the server issues a short-lived, single-use random challenge bound to the action, request ID, owner device ID, and expiry. The Owner Mobile signs the canonical challenge; the server verifies the signature and consumes the challenge atomically.
- Bind the owner device record to the public-key fingerprint. A bearer token alone must not authorize owner approval, rejection, recovery, or device-management actions.
- If hardware-backed key generation or required verification is unavailable, fail closed for Owner enrollment or require an explicitly reviewed secure fallback; never silently downgrade to IP/MAC identity.

## Owner Mobile invariants

1. Exactly one active Owner Mobile per JARVIS owner account.
2. Only a valid signature from the registered Owner Mobile key can approve or reject device/browser access requests.
3. No website/browser session, Windows agent, or ordinary Android device can set or clear `is_owner_device`, change the owner public key, create another owner, revoke the Owner Mobile, or alter its key binding. An authenticated website session may revoke any non-owner device.
4. Ordinary device-revoke endpoints must reject attempts to target the Owner Mobile, even if the caller is authenticated as the website owner.
5. Owner replacement is not a normal approval action. It requires a separate recovery ceremony with strong re-authentication, one-time recovery authorization, notification/audit logging, and explicit confirmation. A replacement key must not be enrolled from a normal website session alone.
6. The Owner Mobile cannot approve itself through the normal device-approval flow.
7. If the Owner Mobile is lost, the system must fail closed for privileged approvals until the documented recovery ceremony is completed. Do not add a hidden admin bypass.

## Other-device and website/browser access

- Every new Android device, Windows laptop, and browser/website session is a separate pending access request.
- Pending requests receive no authenticated application session or device token until approved.
- The Owner Mobile displays request type/platform, user-supplied label, request time, and a short request fingerprint. Treat labels and IP/location as untrusted context only, never as identity proof.
- The Owner Mobile provides explicit **Approve** and **Reject** actions. Reject must permanently consume that request ID/code, record a rejection event, and prevent replay.
- Requests initiated from the website or another device are not self-approved by that website/device. They must be approved or rejected from the Owner Mobile.
- Website sessions may show pending/rejected status, but must not approve, reject, revoke, or modify the Owner Mobile or its cryptographic identity.
- A rejected request must not be able to obtain a session by retrying the same request, reusing a pairing code, changing IP/MAC, or replaying a previous response. A fresh request requires a fresh owner decision.

## Laptop / Windows access

- Windows is temporary-only in the normal approval UI; remove the permanent option for Windows.
- Default proposed duration: 2 hours. The Owner Mobile may choose a temporary duration within the server's enforced 1–720 hour bound; there is no permanent Windows session option.
- On expiry, revoke the laptop session and reject all subsequent heartbeat/command/permission requests.
- A laptop must request approval again after expiry or revocation.
- No laptop or Windows Agent credential can approve or reject any other device.

## Other Android devices

- Each Android device requires its own pending request and separate Owner Mobile decision.
- If approved, it receives its own device ID and independent credential.
- The Owner Mobile can revoke an approved secondary Android device; it cannot revoke itself through ordinary device-management UI.

## Browser / website sessions

- A browser is a device/session class, not the Owner Mobile.
- A new browser/device session must be pending until the Owner Mobile approves it.
- Existing PIN login alone must not bypass the pending approval gate for a new browser identity.
- Browser identity must use a server-issued, secure, HttpOnly session binding plus an enrollment challenge; do not rely on IP or MAC. Browser storage can be cleared or copied, so browser trust is revocable and must never have Owner privileges.
- Website UI may request access and show status. Approval/rejection decisions remain Owner Mobile-only. An authenticated website session may revoke non-owner devices only; server-side checks must make Owner Mobile revocation impossible.

## Required server-side enforcement

- Add owner public-key registration and challenge/verify endpoints with nonce expiry, one-time consumption, action/request binding, replay protection, rate limits, and audit events.
- Use atomic conditional SQL with `RETURNING` for request approval/rejection, challenge consumption, owner-key binding, and revocation to prevent races.
- Add a pending access-request table with opaque random request IDs, request type/platform, request metadata, expiry, state (`pending`, `approved`, `rejected`, `expired`), and timestamps. Store only hashes of one-time secrets.
- Add explicit authorization helpers for owner-key proof. Do not use the `is_owner_device` database flag alone as proof of authority.
- Enforce owner immutability in every owner/device management route, including website endpoints and direct API calls.
- Keep CSRF and same-origin protections for browser routes; use signed challenges for Owner Mobile privileged actions.
- Never log private keys, raw tokens, pairing codes, or full challenge secrets.

## Required tests before release

- IP, SIM, MAC, user-agent, and device-name changes do not change Owner identity.
- Copying the Owner device ID or bearer token without the private key cannot perform privileged actions.
- Forged, expired, replayed, cross-action, cross-device, and concurrently consumed challenges fail.
- Browser, laptop, secondary Android, and website sessions cannot approve/reject requests or mutate/revoke/replace Owner Mobile.
- An authenticated website session can revoke a non-owner Windows, Android, or browser device; it cannot revoke the Owner Mobile.
- Owner Mobile can approve and reject website/browser, Windows, and secondary Android requests.
- Rejected requests cannot claim a session or replay a pairing code.
- Windows never receives permanent session type; expiry/revocation is enforced on every API path.
- Owner Mobile remains unaffected when other devices are rejected, revoked, expired, or compromised.
- Owner recovery is tested independently, including lost phone and invalidated Keystore key.
- Full CI, Android unit/instrumentation tests, Windows tests, and physical-device tests pass.

## Rollout and safety constraints

- Implement on `feature/universal-device-control` only.
- Do not merge to `main` or deploy to the live Render service until all tests and physical-device validation pass.
- Keep Remote Execution disabled:
  - `JARVIS_ENABLE_REMOTE_EXECUTION=false`
  - `JARVIS_DEVICE_COMMAND_RELAY_ENABLED=false`
  - `JARVIS_DEVICE_EXECUTOR_ENABLED=false`
- Do not enforce credential expiry on existing devices until server, Android, Windows, browser approval, and Owner recovery are coordinated.
- Keep the current Owner Mobile enrollment/recovery path unchanged until the new cryptographic bootstrap and recovery flow are fully implemented and tested; avoid locking the user out.


## Implementation audit — 2026-11-03

The current development-branch code has been inspected before beginning implementation.

### Confirmed current behavior

- The current Owner Mobile is identified by a database row with `is_owner_device = 1`, Android platform, `session_type = 'owner'`, and an active bearer token.
- The Android agent currently stores its bearer token encrypted with Android Keystore AES-GCM. This protects token-at-rest, but it is **not** an asymmetric Owner identity key and does not prove possession of a signing key for privileged actions.
- The current owner pairing endpoint authorizes using the bearer token only. A copied bearer token could therefore impersonate the current Owner Mobile for that endpoint.
- The current initial Owner enrollment still uses the website-created, eight-digit, five-minute pairing code and the generic device claim endpoint. It does not register or verify a public key.
- The current Android UI offers pairing and owner pairing-code creation, but it does not yet provide cryptographic Owner enrollment or signed approval/rejection actions.
- The backend currently has device and pairing tables, but no dedicated Owner public-key binding, single-use signed-challenge, or pending access-request workflow.
- The Windows permanent-session restriction and Owner-target revoke guard are present in the development branch, but they do not replace cryptographic Owner authorization.

### Safe implementation order

1. Add and test the Android P-256 signing-key lifecycle, including hardware security-level checks, key invalidation handling, and public-key export. Do not alter the existing bearer-token store.
2. Implement server-side Owner bootstrap as a one-time, atomic enrollment ceremony. The bootstrap must not be repeatable using an ordinary website session or a bearer token alone; define and test its recovery and lockout behavior before enabling it.
3. Add server-side public-key registration, short-lived action-bound challenges, signature verification, atomic one-time challenge consumption, replay protection, and audit events. Add a vetted cryptography dependency with a pinned compatible range before relying on ECDSA verification.
4. Add pending access requests and Owner-signed approve/reject actions. A pending device must receive no application bearer token until approval.
5. Bind every privileged owner operation to verified proof of possession, not merely the `is_owner_device` flag or device bearer token.
6. Add Android UI, browser status/revoke-only behavior, Windows temporary-only enforcement, and automated negative/security tests.
7. Run both CI workflows and physical Android/Windows tests. Only then consider any release or deployment.

### Enrollment safety hold

Do not create a new Owner Mobile row, issue an Owner pairing code, rotate credentials, revoke an existing device, or change production data as part of this code-audit stage. Do not deploy or merge this incomplete work. The existing pairing path remains unchanged until the replacement bootstrap is implemented end-to-end and independently tested.

### First implementation increment — cryptographic primitive only

- Added `security/owner_signatures.py` with strict DER SubjectPublicKeyInfo parsing, P-256-only enforcement, SHA-256 ECDSA verification, bounded Base64/challenge inputs, and public-key SHA-256 fingerprinting.
- Added `tests/test_owner_signatures.py` covering valid signatures, modified challenges, wrong signing keys, non-P-256 curves, RSA rejection, malformed/oversized inputs, and fingerprint stability.
- Initially added `cryptography>=44.0.0,<47.0.0`; this historical range was superseded after the dependency audit. The current `requirements.txt` range is `cryptography>=50.0.0,<51.0.0`.
- This is a low-level primitive only. It is **not yet connected to Flask routes or database authorization**, does not provide challenge issuance/atomic replay prevention, and does not enroll or identify the Owner Mobile. Do not treat the system as cryptographically owner-protected until those layers and Android signing-key integration are complete and tested.

### Second implementation increment — Android signing-key primitive

- Added `android/app/src/main/java/com/jarvis/assistant/AndroidOwnerSigningKey.kt`.
- The helper generates an EC P-256 (`secp256r1`) key pair in Android Keystore, prefers StrongBox on Android 9+ when available, and otherwise accepts only a key verified as hardware-backed by Android Keystore.
- The private key is never exported. The helper exposes the DER-encoded public key as Base64 and signs bounded challenge strings with SHA-256 ECDSA.
- Existing or newly generated keys that cannot be verified as hardware-backed fail closed. A partial/corrupt key entry is not silently replaced.
- This helper is intentionally not wired to the existing pairing or privileged API routes. It does not enroll the Owner Mobile, attest the device to the server, issue challenges, prevent replay, or authorize approvals.
- The first dependency range for server-side ECDSA verification failed the dependency audit: `cryptography 46.0.7` was reported with known vulnerabilities by the CI audit. The requirement was raised to `cryptography>=50.0.0,<51.0.0`; the corrected audit and Android build workflows are running against commit `421f473510dd305b577ed60fd6e16158b477799e`.
- No CI result for that corrected commit has been confirmed yet. No physical-device test has been run. Keep the Owner enrollment safety hold in force.

### Fourth implementation increment — immutable Owner key registry primitive

- Added `security/owner_key_registry.py` and `tests/test_owner_key_registry.py`.
- The registry validates P-256 public keys, stores the public key and SHA-256 fingerprint, and enforces one key per owner and one owner per Owner device with database uniqueness constraints.
- Binding is permitted only for an active Android device row already marked as the Owner Mobile, and only when trusted server-side enrollment code supplies hardware-backed verification. A repeated registration cannot replace the existing key.
- The helper is intentionally not exposed through a route. It assumes the caller has completed the separately reviewed one-time bootstrap ceremony; no ordinary website session or bearer-token route may call it directly.
- CI on commit `8b16e9caac4366fd7c222d45f82506765d286bf8`: JARVIS Module Tests PASS. Android CI failed to compile because two Kotlin helper methods had identical Boolean signatures despite different parameter names. Fixed by renaming the preferred-StrongBox wrapper and the low-level generator; rerun is pending.
- CI for the registry helper commit `8ad918a3996fb4387571bbd435e84b603fd7b7fe` is still running; the follow-up Android compile fix is commit `3ae26318bda22a1c0380ec7349b662b902cc90cd`.
- No enrollment route, bootstrap secret, pending request flow, or privileged action integration has been enabled. No production data or live deployment has been changed.

### Fifth implementation increment — one-time bootstrap token primitive

- Reworked `security/owner_key_registry.py` so the bootstrap token hash and eventual public-key binding live in the same immutable owner row.
- A trusted operator-side caller can create a random 256-bit one-time bootstrap token with a maximum 15-minute lifetime. Only its SHA-256 hash is stored; the raw token is returned once.
- An expired, not-yet-enrolled bootstrap can be reissued for the same Owner device. A completed public-key binding cannot be replaced or reissued through this helper.
- Bootstrap completion uses one conditional SQL `UPDATE ... RETURNING` to validate the token hash, expiry, active Owner Mobile database row, and unused state while storing the public key/fingerprint. This avoids a separate consume-then-insert race.
- Added tests for unauthorized call-site guard, token hashing, expiry, one-time use, reissue after expiry, wrong token/device, revoked Owner, P-256-only keys, and immutable enrollment.
- **Important security boundary:** the operator authorization argument is a trusted-code precondition, not an HTTP credential. No Flask route may expose token issuance. A reviewed operator CLI and a separate development database must exist before any token is generated. No token has been generated.
- **Attestation remains a blocker:** Android currently checks hardware backing locally, but the server does not yet verify Android Key Attestation certificates/challenge binding. The enrollment helper therefore requires a server-verified attestation result and must not be called with a client-supplied boolean.
- The current Turso wrapper sends each SQL statement as a separate pipeline request; do not split the atomic bootstrap completion into multiple calls. The single conditional update is intentional.
- Current CI for the latest branch commit is pending. No route, Android enrollment UI, recovery flow, or privileged action endpoint has been enabled.

### Sixth implementation increment — Android Key Attestation material

- Added `createAttestedKeyMaterial()` to `AndroidOwnerSigningKey.kt`.
- It creates a fresh P-256 Android Keystore signing key with the server-provided 16–128 byte attestation challenge, requests StrongBox first and hardware-backed TEE fallback second, and returns the public key plus the X.509 certificate chain as Base64 DER.
- It refuses to overwrite an existing signing-key alias, requires hardware backing locally, requires a certificate chain with at least a leaf and issuer, and verifies that the leaf certificate public key matches the generated public key.
- The locally returned `hardwareBacked` flag is informational only. The backend must not trust it; only independently verified certificate-chain and attestation-extension evidence can authorize enrollment.
- Android's official guidance requires server-side chain validation against Google's current attestation trust roots, certificate revocation checks, and parsing the Android Key Attestation extension. The trust-root set is versioned/updated; the documentation notes a new root begins signing chains on 2026-02-01. Do not hardcode only the older root.
- The backend verifier is **not implemented yet**. It must use a maintained Android Key Attestation verification library or an equivalently reviewed ASN.1 parser, validate the certificate chain against the current Google roots, check the official revocation status list, validate the challenge, verify P-256 public-key correspondence, and require TEE or StrongBox security level. It must also enforce any app/package identity constraints that are applicable to JARVIS.
- The Android helper only prepares attestation material; it does not call an API, enroll a key, or grant Owner privileges. No bootstrap token has been issued.
- CI: commit `07403ae2df09dbdfa68d2c2343e8c1c6f50d7634` has both JARVIS Module Tests and Android CI passing. The new attestation-helper commits `98111fac241b851f184579ff7bebb08013b2ec1b` and `cd3f1d5801be381cf997a07a29de06f96e7c798b` have fresh CI runs pending at the time of this update.

### Seventh implementation increment — verifier architecture decision

The official Android-owned verifier repository was reviewed before selecting a backend implementation. It is a Kotlin/JVM library (not an Android-only SDK) and exposes verification results including the attested public key, security level, verified boot state, and device information. Its documented verifier supports Google trust anchors, a revocation-status provider, a time source, an expected Attestation Application ID, and challenge checking.

**Decision:** do not write a custom Python ASN.1/X.509 attestation parser and do not trust Android's client-side `hardwareBacked` boolean. The authoritative verifier should run in a separately isolated JVM service, not on the Android device and not as custom parsing code embedded in Flask.

Proposed private service contract (not implemented or exposed yet):
- Flask issues a cryptographically random, one-time attestation challenge with a short expiry and binding to the pending owner/device bootstrap.
- Android sends the challenge, P-256 public key, and full DER certificate chain to the authenticated enrollment handoff.
- Flask forwards the bounded payload over Render's private network to a verifier service; the verifier has no public ingress.
- The verifier uses Google's maintained `android/keyattestation` Kotlin/JVM library with Google trust anchors and a regularly refreshed, cache-controlled revocation status list. Fail closed if roots or revocation data are unavailable or stale.
- Require exact challenge match, expected JARVIS package name and signing-certificate SHA-256 digest, attested P-256 key equality, StrongBox or TEE security level, locked bootloader, and `Verified` verified-boot state. Any policy relaxation must be separately reviewed.
- The verifier returns only a minimal signed/ authenticated verification result; Flask performs the one-time atomic bootstrap-token/key binding. The client cannot supply the verification result or hardware-backed flag.
- The verifier must enforce request-size limits, strict certificate-count/DER-size limits, timeouts, no public endpoint, service authentication, and no logging of certificate payloads or bootstrap secrets.
- Build and test the verifier against Google's upstream positive/negative test vectors before connecting it to Flask. Pin an audited upstream commit or published artifact; do not depend on an unpinned branch or dynamically downloaded roots at build time.

**Blockers before implementation:** confirm a supported JARVIS release signing certificate SHA-256 digest (debug and release signatures differ), decide the verifier service runtime/deployment boundary, pin the upstream verifier version, and design a fail-closed revocation cache refresh policy. The current app has no production signing identity suitable for a trusted release-app allowlist yet.

No Flask enrollment route, verifier service, bootstrap token, owner public-key enrollment, or privileged approval endpoint was created in this increment. Existing owner access remains unchanged.

### Eighth implementation increment — prevent premature non-attested Owner key creation

- Hardened `AndroidOwnerSigningKey`: `publicKeyBase64()`, `signChallenge()`, and `isHardwareBacked()` now read an existing key only. They no longer silently create a non-attested key before the server-challenge enrollment flow.
- The only key-creation path in this helper is now `createAttestedKeyMaterial(serverChallenge)`. This prevents an earlier convenience call from occupying the Owner alias with a key that has no server-bound attestation challenge.
- This is a source-level safety fix; it does not register a key or authorize any action.

### Verifier implementation gate — source provenance and app identity

- Reviewed the official `android/keyattestation` repository and current verifier API. It is the preferred verifier over a custom parser. Its source currently exposes a Kotlin/JVM verifier with Google trust anchors, revocation serials, challenge checking, attestation application ID constraints, security-level checks, and root-of-trust checks.
- The latest upstream `main` commit observed during review is `0e3ac2fdd54799d779e1979a96fbcba0361b2089`; GitHub reports that commit as **unsigned**. Do not consume a moving branch or blindly vendor this snapshot. Before pinning, review the exact commit and its dependency graph, verify upstream source provenance, and choose a reproducible immutable source/artifact.
- The project does not currently configure a release signing identity in `android/app/build.gradle.kts`; CI only builds a debug APK. Therefore there is no verified production app-signing certificate digest to put in the verifier's Attestation Application ID allowlist. A debug signing digest must never be accepted as the production Owner app identity.
- Do not create or deploy the verifier service until the release signing key is securely established, the exact package/signing digest is verified from a signed release artifact, the upstream verifier snapshot is reviewed/pinned, and revocation-list freshness behavior is tested.
- Revocation policy: use Google's official status endpoint and honor its Cache-Control freshness. If the list is unavailable, malformed, or beyond the accepted freshness window, reject enrollment. Do not fall back to an empty revoked-serial set.
- The app's current Android helper only requests hardware-backed storage locally; that is not server proof. Server acceptance still requires independently verified chain and extension claims.


### Verifier source review — tagged release and reproducible build gate

A follow-up review checked the upstream repository's published tags and release metadata rather than relying only on its moving default branch:

- The newest published tag observed is `v0.4`, pointing to commit `621149c4ebaeeea844d6f43098687c73c4d370a3`. GitHub reports the target commit as unsigned. The preceding `v0.3` target is also reported unsigned.
- The `v0.4` GitHub release has no attached binary assets. The upstream build publishes a Maven publication from source; the checked source defaults to a snapshot version unless an explicit release version is supplied.
- The tagged source is a Kotlin/JVM library and its Gradle build requests Java 21. Its declared runtime dependencies include Bouncy Castle, protobuf, Guava, Gson, CBOR, Kotlin coroutines, and AndroidX annotations. These require a version-specific dependency and vulnerability review before inclusion in a verifier image.
- The README explicitly requires challenge freshness/replay handling and checking the Attestation Application ID; it also warns that an attestation challenge by itself does not fully prevent relay attacks. JARVIS must retain its own server-side single-use challenge binding and verify the expected package/signing certificate identity.
- Apache-2.0 licensing is present in the tagged source. This is a license observation, not a supply-chain provenance guarantee.

**Decision remains: do not vendor or consume this dependency yet.** An unsigned tag/commit and no attached binary release mean the exact source snapshot, dependency graph, build output, and provenance still need independent review and reproducible verification. The verifier service remains blocked until the JARVIS release signing certificate is established and the verifier's trust-root/revocation freshness tests are ready. No verifier dependency, service, endpoint, token, or Owner enrollment was added by this review.


### Android Key Attestation verifier provenance review — 2026-11-03

Official Android guidance was rechecked against the current Google/AOSP documentation before selecting a server verifier.

- Google requires server-side validation of the X.509 chain against the Google attestation trust roots and checking every certificate against Google's attestation revocation status list. The status endpoint is `https://android.googleapis.com/attestation/status`; its HTTP `Cache-Control` policy governs refresh frequency. The verifier must retain the last successful fetch time and fail closed when the revocation data is missing or too stale for the configured policy.
- The additional Google attestation root documented as beginning to sign chains on 2026-02-01 must be included in the trusted-root set. Do not pin only the older root.
- Parse and enforce the attestation extension, not just certificate-chain validity: exact server challenge, P-256 public-key match, TEE or StrongBox security level, expected JARVIS package name, expected app-signing certificate SHA-256 digest, and the chosen locked-bootloader / Verified Boot policy. A client-supplied `hardwareBacked=true` flag is never evidence.
- AOSP defines `RootOfTrust.deviceLocked`, `verifiedBootState`, and `AttestationApplicationId` (package names and signing-certificate digests); these are server-verifiable attestation claims, not values to trust from app JSON.

Verifier candidate review:
- The Google-maintained `android/keyattestation` repository's `v0.4` tag currently resolves to commit `621149c4ebaeeea844d6f43098687c73c4d370a3`.
- GitHub reports that exact commit as **unsigned**. The checked-in Gradle build requests Java 21 and brings a substantial dependency graph (including Bouncy Castle, protobuf, CBOR, Gson, Guava, Kotlin coroutines, and AndroidX annotations).
- The inspected release tag has no independently verified signed commit provenance in the current review. Do not add it as an unreviewed runtime dependency or consume an unpinned branch. Before adoption, independently verify the exact source snapshot, dependency graph, license, reproducible build/test output, upstream vectors, and update process for Google roots/revocation data. If that cannot be established, implement the isolated verifier from audited source with a pinned dependency lock and independent test vectors.
- The verifier must run server-side in an isolated private service, not on the Android client and not in the public Flask process. Flask forwards bounded DER certificate data and the one-time challenge over authenticated private networking. The verifier returns only a minimal authenticated result; raw certificates and secrets are not logged.

Release identity remains a hard blocker:
- The JARVIS release signing certificate SHA-256 digest has not yet been extracted from a signed release artifact.
- Debug signing is not an acceptable substitute for the production release identity.
- Do not finalize the expected `AttestationApplicationId` signing digest or enable Owner enrollment until the release signing identity is established and independently checked.
- No release keystore or passwords are stored in the repository; never request or transmit signing passwords in chat.


### Official Android verifier source and platform attestation options — 2026-11-03

A further source review found Google's Android-maintained Key Attestation Library in the Android Gitiles repository (`platform/external/android-key-attestation`). Its README describes server-side certificate-chain validation as the recommended practice and says the library is maintained alongside Android's key-attestation capabilities. This is a stronger provenance candidate to evaluate than an unverified third-party mirror, but it is not automatically approved: pin an exact immutable revision, audit its build and transitive dependencies, verify the license, and reproduce its tests before adoption.

Google's current Android guidance also recommends evaluating Play Integrity API as the managed route for platform attestation. It may simplify certificate/root/revocation maintenance, but JARVIS must first establish whether the app's distribution and account setup satisfy Play Integrity requirements and whether its verdict semantics meet the Owner-key binding policy. Do not replace the explicit Android Keystore P-256 signing key with a generic integrity verdict; the backend still needs proof of possession of the exact registered public key for every privileged action.

Decision remains **no verifier dependency selected and no Owner enrollment enabled** until source pinning, package/signing identity, private verifier boundary, revocation freshness, and test vectors are independently verified.


### Verifier source-selection correction — 2026-11-03

The upstream review distinguishes two separate candidates; they must not be conflated:

- Google's Android Gitiles mirror of `platform/external/android-key-attestation` describes its library as maintained alongside Android and intended for production use, and provides server-side chain-validation sample code. The reviewed HEAD tree was `a2f7b817e4905d41e1e7c6696709668b9968e827`. This is a platform-maintained ASN.1/attestation-record parser and sample, not automatically equivalent to a complete modern verifier.
- Android Developers' current guidance recommends the Kotlin verification library at `github.com/android/keyattestation` for certificate-chain verification, including edge cases. Its verifier supports Google trust anchors, revocation status, time sources, challenge checks, and Attestation Application ID constraints. Its README warns that challenge-only checks do not fully prevent relay attacks and requires binding to request-specific data.
- The old `google/android-key-attestation` GitHub repository is archived/deprecated; do not select it.
- The newer Kotlin verifier candidate remains subject to immutable source pinning, commit-signature/provenance review, reproducible build, dependency audit, and test-vector review. A release tag or repository README alone is not sufficient evidence of a trusted binary.

Updated decision: evaluate the modern Kotlin verifier as the preferred complete verifier candidate; use the Gitiles library only as a separately reviewed parsing/reference implementation if needed. Do not vendor either yet. Keep private server-side verification, exact JARVIS package/signing-certificate constraint, request-bound short-lived challenge, revocation freshness, and fail-closed behavior mandatory.


### Play Integrity recommendation and Owner-key proof separation — 2026-11-03

The October 2025 Android Developers security guidance explicitly recommends Play Integrity API as the preferred managed route for Android platform attestation, noting that Google handles underlying platform key-attestation implementation, root rotation, and key-related outages. Direct certificate-chain verification remains a valid alternative, but requires the relying party to maintain trusted roots and revocation freshness itself.

This recommendation changes the evaluation order:

1. Evaluate Play Integrity API first for app/device integrity, provided JARVIS distribution, Google Play Console / Cloud project configuration, licensing/quotas, and device support are compatible.
2. Independently preserve the JARVIS Owner P-256 signing key and challenge-response proof-of-possession. A Play Integrity verdict alone is not the Owner private key and cannot authorize Owner actions.
3. Bind each integrity token to the exact server-issued, short-lived, single-use enrollment or action challenge using the documented request-hash/nonce mechanism; validate the token server-side and reject stale, replayed, mismatched, or unexpected app identity/verdicts.
4. If policy requires explicit attestation of the exact generated Owner public key's hardware security level and key authorizations, evaluate direct Android Key Attestation in addition to Play Integrity. Do not assume an app/device integrity verdict alone proves properties of that specific generated key.
5. Only retain a direct certificate verifier if a documented requirement cannot be satisfied by Play Integrity and the verifier's source, roots, revocation handling, and test vectors pass independent audit.

No Play Integrity or verifier integration is implemented by this documentation decision. No Owner enrollment or privileged Owner action is enabled. Release signing identity, Google Play distribution eligibility, exact request binding, verifier trust, and server-side validation remain blockers.


### Play Integrity feasibility gate for JARVIS distribution — 2026-11-03

Official Play Integrity documentation confirms that the backend must validate the decoded verdict's request details before using integrity labels. For Standard requests, bind a digest of the complete security-relevant request in `requestHash`; for Classic requests, use a server-generated unique, URL-safe nonce and validate it exactly. Request tokens as close as possible to the protected action, do not cache verdicts, and apply a tiered policy rather than treating the API as the only anti-abuse control.

The baseline verdict checks include:
- Exact expected request package name and exact requestHash/nonce equality, with a server-side unexpired, single-use challenge record.
- `appRecognitionVerdict == PLAY_RECOGNIZED` when the policy requires Play-recognized app identity.
- `appLicensingVerdict == LICENSED` only when Play installation/licensing is a deliberate product requirement.
- A configured minimum `deviceIntegrity` label, with explicit policy for devices returning weaker labels or no labels.
- Server-side validation through Google's documented decode/verification flow; never trust a client-decoded or client-asserted verdict.

**Distribution compatibility is not yet established.** The current JARVIS debug APK artifact is a CI debug build and does not prove Google Play distribution, Play App Signing identity, Play Console configuration, or production licensing eligibility. If JARVIS is distributed by direct APK sideloading, a strict `PLAY_RECOGNIZED` / `LICENSED` policy may reject legitimate installs. Do not weaken the policy silently: first decide the intended distribution channel and test real devices/install paths.

The API's integrity verdict is supplementary to, not a replacement for, the Owner P-256 private-key signature. Privileged Owner actions still require a signature over the exact server challenge/action/target, and the server must atomically consume that challenge once. Do not cache verdicts or allow a valid integrity token to authorize a different action or later session.

No SDK dependency, Cloud project, Play Console setting, API route, or enforcement behavior has been changed. Play Integrity remains an evaluation candidate pending distribution decision, signing identity, backend verification design, quotas/cost review, and real-device compatibility tests.


## Distribution-channel decision gate — 2026-11-03

The current Android project produces a debug APK for direct testing. Its package ID is `com.jarvis.assistant`; no Play Integrity SDK or Play Console linkage is configured in the repository. Do not assume the current debug APK can satisfy Google Play app-recognition or licensing verdicts.

Official Play Integrity semantics relevant to this project:
- `PLAY_RECOGNIZED` means the package and signing certificate match a version distributed by Google Play.
- `LICENSED` means the user acquired/updated the app through Google Play; a sideloaded APK can return `UNLICENSED`.
- Google documents that apps distributed exclusively outside Google Play should not require `PLAY_RECOGNIZED` or `LICENSED`; an app distributed both on and outside Google Play may require recognition while not requiring licensing. These are policy choices, not a reason to weaken the independent Owner key proof.

Until the distribution channel is explicitly selected, keep Play Integrity integration and any strict verdict allowlist out of the privileged Owner enrollment path. The independent P-256 Owner signature, verified hardware-backed key attestation, one-time bootstrap, challenge binding, and recovery requirements remain mandatory. Play Integrity is an additional app/device risk signal and must never substitute for the Owner private-key signature.

| Distribution model | App recognition policy | Licensing policy | Required independent Owner proof |
| --- | --- | --- | --- |
| Google Play only | Require `PLAY_RECOGNIZED` | Require `LICENSED` | P-256 signature + verified key attestation |
| Direct APK only | Do not require Play recognition | Do not require Play licensing | P-256 signature + verified key attestation; assess device integrity separately |
| Both channels | Require recognition for Play release; define separate, signed direct-build allowlist | Do not require licensing for direct APK | P-256 signature + verified key attestation; bind each release certificate/build channel explicitly |

No APK certificate digest has yet been approved for the server allowlist. The debug signing certificate is not a release identity. Do not register debug or unknown certificates as production Owner app identity. A release certificate digest must be extracted from the actual signed release artifact and reviewed before enrollment is enabled.


### Confirmed distribution choice — direct APK through JARVIS website — 2026-11-03

The project owner selected **direct APK distribution through the JARVIS website** (currently referenced as `https://jarvis.institute/`), not Google Play Store distribution.

Consequences for implementation:
- Treat the website as the official APK download and update channel. Do not plan a Play Store release as part of this delivery.
- Do not require Play-only `PLAY_RECOGNIZED` or `LICENSED` verdicts for the direct-download release. This is a channel compatibility decision, not a reduction in Owner authentication requirements.
- Keep the independent P-256 Owner signature and server-verified hardware-backed key attestation mandatory for Owner enrollment and privileged actions. Evaluate device integrity separately and document the accepted policy before enforcement.
- Website update delivery must use a production-signed release APK, immutable versioned artifacts, HTTPS, SHA-256 published alongside each APK, release notes, and a server-controlled latest-version manifest. The Android app must verify the APK signing certificate/package identity and use Android's supported package-installer flow; it must never silently install or bypass Android user consent.
- Do not publish CI debug APKs as production updates. Do not use a debug signing certificate as the Owner app identity. Extract and review the release signing certificate digest from the actual signed release artifact before configuring any server allowlist.
- Website hosting, update API/manifest, Android in-app update prompt, release signing, rollback strategy, and end-to-end upgrade tests are **not yet implemented or verified**. The website deployment must be planned separately and must not modify the live Render backend or production database.
- Until the website release pipeline and physical-device upgrade tests pass, keep the current production website/app distribution untouched.

This choice resolves only the distribution-channel question. It does not authorize Owner enrollment, production deployment, a Play Integrity dependency, or a change to the protected `main` branch.


## 2026-11-03 — Active Owner challenge guard and integration boundary

- `security/owner_challenges.py` now creates a challenge only when the exact `jarvis_devices` row is an active Android Owner device: matching owner/device IDs, `platform='android'`, `session_type='owner'`, `is_owner_device=1`, not revoked, and not expired.
- Challenge consumption repeats the same active-Owner predicate inside the atomic `DELETE ... RETURNING` statement. Revocation, expiry, or Owner-role removal therefore blocks consumption of a previously issued challenge.
- The challenge insertion uses `INSERT ... SELECT ... RETURNING` and fails closed if no active Owner row matched. Unit fixtures now explicitly create the minimal active Owner device row.
- The module remains a persistence/cryptographic primitive, not an enabled Flask feature. Existing pairing and privileged routes remain bearer/session-based and are not yet protected by Owner signatures.
- **Critical integration boundary:** one-time challenge consumption and the resulting approve/reject/revoke database mutation must be one indivisible transaction. The current `TursoConnection.execute()` sends each SQL statement as a separate request; do not call `verify_and_consume_owner_challenge()` and then perform a separate action statement and claim the overall action is atomic. Before wiring routes, implement and test a supported transaction/batch boundary (or a reviewed single-statement design), including concurrent replay and concurrent revoke tests.
- No production schema, live database, `main` branch, or Render deployment was changed.



## 2026-11-03 — Current Android-recommended verifier review

A fresh check of the current Android developer security guidance changes the preferred verifier candidate:

- Android's current documentation explicitly recommends the Kotlin Android Key Attestation verification library and says to move from alternative verifiers to it. It also reiterates that validation must happen on a separate trusted server, not on the device being attested.
- The maintained repository is `android/keyattestation` (not the archived `google/android-key-attestation` predecessor). Its API supports Google trust anchors, a revocation-status provider, challenge checking, and verification results containing the attested public key, security level, and verified-boot state. Its README also calls out checking the Attestation Application ID to bind the attestation to the expected package and signing certificate.
- The current upstream `main` HEAD observed on 2026-11-03 is `0e3ac2fdd54799d779e1979a96fbcba0361b2089` (2026-10-30). GitHub reports the commit as unsigned. The repository has an Apache-2.0 license and source tests, but the absence of a signed commit/release means source provenance still needs an independent reproducible-build review.
- The inspected Gradle build uses Kotlin 2.2.0, Java 21, and a non-trivial dependency graph (including Bouncy Castle, protobuf, CBOR, Gson, Guava, and Kotlin coroutines). JARVIS Android CI currently uses JDK 17, so this library cannot simply be dropped into the existing Android build or current runtime without a deliberate Java 21 verifier-service decision and dependency/security audit.
- The library generates Google trust anchors from its checked-in `roots.json`; the verifier service must still have a tested update process and must use Google's current root set, including the root that began signing on 2026-02-01. Its revocation provider must honor HTTP cache freshness and fail closed on missing, malformed, or stale status data.
- Google's official documentation requires server-side chain validation, revocation checks, and parsing the first trustworthy attestation extension in the chain. JARVIS must additionally enforce the exact server challenge, P-256 public-key correspondence, expected JARVIS package/signing digest, hardware security level, and locked/Verified boot policy. The attestation challenge alone is not a substitute for JARVIS's one-time server-side enrollment and relay protections.

**Updated decision:** make `android/keyattestation` the first candidate for a controlled Java 21 private-verifier prototype, but do not add it to production dependencies or deploy it yet. First pin the exact upstream source revision, independently audit and lock its transitive dependencies, reproduce its tests, add JARVIS-specific valid/invalid attestation vectors, and test root/revocation freshness behavior. If provenance or reproducibility cannot be established, stop rather than silently trusting an unsigned moving branch.

No dependency, verifier service, endpoint, signing identity, bootstrap token, Owner enrollment, production data, or deployment was changed by this review. The Owner enrollment safety hold remains active.
