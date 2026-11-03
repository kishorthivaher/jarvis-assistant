# JARVIS Android

Native Android client for the existing JARVIS Flask service.

## Development backend configuration

The Android app does **not** hardcode or default to the live production Render service. By default it targets the Android emulator host `http://10.0.2.2:5000` for a locally running Flask development server. Override with `-PjarvisBaseUrl=https://YOUR-DEV-HOST` when building against a dedicated development backend. The build accepts HTTPS URLs or local development hosts only; cleartext HTTP is enabled only in the debug manifest. Android remote execution is disabled by default; explicitly opt in only for a controlled development test with `-PjarvisAndroidRemoteExecution=true`. Never point this development branch build at production until explicitly approved.

## Current first build

- Kotlin + Jetpack Compose native Android interface
- Existing six-digit JARVIS PIN login
- Reuses the existing Flask `/auth/login`, `/history`, `/chat`, and `/auth/logout` routes
- Conversation history and permanent memory remain in the existing Turso-backed backend
- Microphone speech-to-text using the Android speech recognition service
- Spoken AI replies using Android TextToSpeech
- Session cookie persistence between app launches
- Native Android owner-mobile bootstrap using the website's one-time 8-digit pairing code; the first trusted owner slot is Android-only
- After bootstrap, only the registered owner mobile's device token can create new Windows/Android pairing challenges; the website cannot approve additional devices
- Owner-mobile approval UI selects Windows/Android, Temporary (1–720 hours) or Permanent access, and displays a five-minute one-time pairing code
- Exactly one owner mobile, one temporary additional device and one permanent additional device are allowed; temporary tokens are rejected by the backend after their selected expiry
- Device token encrypted with AES-GCM using a non-exportable Android Keystore key
- Authenticated heartbeat and per-device permission synchronization every 60 seconds while foregrounded, plus WorkManager background sync at Android's 15-minute minimum interval (subject to OS scheduling)
- Android remote operations are opt-in at build time and limited to read-only `device.status` and `apps.list`; both require a server-side relay enablement, a per-device capability grant, and a separate owner approval
- HTTPS for remote development hosts; HTTP only for local emulator/loopback development builds

## Build in GitHub Actions

Push to `feature/universal-device-control` or run **Build JARVIS Android APK** manually from the Actions tab. The workflow runs Android operation-policy unit tests before assembling the debug APK. Download the `jarvis-android-debug-apk` artifact from a successful workflow run.

The debug APK is for direct testing and is not a Play Store release. A release build will need a signing key stored securely in GitHub Actions secrets.

## Owner mobile security status

**Cryptographic Owner enrollment is not ready. Do not enroll the personal Owner phone using the legacy website-generated pairing code.**

The Owner trust upgrade is being implemented in stages:
- The intended Owner is one Android phone, enrolled later through a server-issued, one-time attestation challenge.
- The Android client has a P-256 Android Keystore helper that can produce attestation material, but the server-side Google attestation verifier, release app-signing allowlist, enrollment API, signed approval/rejection endpoints, and recovery ceremony are not complete.
- The existing legacy bearer-token pairing flow has not yet been replaced. A pairing code or bearer token from that legacy flow must not be interpreted as cryptographic Owner authentication.
- No Owner key has been registered by this work. Existing access and production data are left unchanged.

Do not use the Owner Mobile approval controls for security-critical enrollment until the complete verifier and server-side signed-action protocol have passed CI and physical-device tests.

## Release signing

Debug CI builds use the normal debug signing identity and are for development testing only. A production release identity must be supplied outside source control through all four environment variables:

- `JARVIS_RELEASE_STORE_FILE`
- `JARVIS_RELEASE_STORE_PASSWORD`
- `JARVIS_RELEASE_KEY_ALIAS`
- `JARVIS_RELEASE_KEY_PASSWORD`

If any variable is partially configured, Gradle fails. If a release task is requested without all four values, Gradle fails closed. Never commit the keystore or passwords. The production certificate SHA-256 must be independently extracted from the signed release artifact and reviewed before it is accepted by the attestation verifier.

## Current limitations

- Private VPN-only networking has not yet been configured. The development backend is still reached over HTTPS; device identity and owner approval are enforced independently of source IP. Do not treat this as a private-network-only deployment yet.
- Background sync uses WorkManager with network-connected constraints and a 15-minute periodic interval; Android may defer it due to Doze, battery optimisation, or OS scheduling. It is not a real-time/always-on connection.
- Remote-operation polling runs only while the app is foregrounded and only in an APK built with `-PjarvisAndroidRemoteExecution=true`. The local executor is restricted to read-only `device.status` and `apps.list`; it revalidates the device identity, platform, structured arguments, expiry, lease, and fresh capability grant before acknowledging a result.

- Voice input is activated by tapping the microphone; always-on wake-word listening is not included in this first build.
- Speech recognition availability and Tamil voice quality depend on the Android device's installed speech and TTS services.
- AI replies require the existing Render backend and its configured Groq quota.
- Android app and backend must use the same existing JARVIS account/PIN.

No backend files, Render settings, database records, or the `main` branch are changed by this Android client.
