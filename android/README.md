# JARVIS Android

Native Android client for the existing JARVIS Flask service.

## Development backend configuration

The Android app defaults to the approved existing production backend `https://jarvis-assistant-f5tw.onrender.com`, so the APK uses the same existing JARVIS account and data. For local development, override it with `-PjarvisBaseUrl=http://10.0.2.2:5000` (Android emulator) or another allowed HTTPS development host. The build accepts HTTPS URLs or local development hosts only; cleartext HTTP is enabled only in the debug manifest. Android remote execution remains disabled by default; do not enable it unless a separate controlled test is explicitly approved with `-PjarvisAndroidRemoteExecution=true`.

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

Run **Build JARVIS Android APK** manually from the Actions tab. The workflow explicitly builds against the approved existing production backend. The workflow runs Android operation-policy unit tests before assembling the debug APK. Download the `jarvis-android-debug-apk` artifact from a successful workflow run.

The debug APK is for direct testing and is not a Play Store release. A release build will need a signing key stored securely in GitHub Actions secrets.

## Admin Device security in the Android app

The Android app includes a native **Admin Security** panel that uses the authenticated WebView session and the same Flask device-management APIs as the website.

- The first Admin Device can be claimed from Android using a six-digit code sent to the configured recovery email.
- The current Admin Device can view active authenticated login sessions.
- The current Admin can transfer the Admin role to another active login after recovery-email OTP verification.
- The current Admin can revoke other active login sessions; the current Admin session is protected by server-side authorization.
- A non-Admin Android login can see that Admin is assigned elsewhere, but cannot list or revoke sessions or transfer Admin.

These controls manage authenticated JARVIS login sessions. They are separate from owner-mobile pairing and the temporary/permanent additional-device pairing options described below. All privileged operations are enforced by the backend; hiding or changing the Android UI does not grant access.

The Admin panel requires the matching backend version containing these Admin Device API routes. The current production Render service is intentionally not updated as part of this development work, so do not treat a production-connected APK as a verified test of these new controls until a matching test backend is available.

## Owner mobile setup

1. Sign in to the development JARVIS website and open Devices.
2. Create the one-time pairing code for **My owner mobile (Android only)**. This is the one-time trust bootstrap.
3. Enter that code in the Android app using **Pair owner mobile**.
4. Once the app reports the owner mobile is paired, use **Approve new device** in the Android app to add a Windows PC or another Android device. Select Temporary and choose 1–720 hours, or select Permanent.
5. Additional device pairing codes cannot be created from the website. Revoke an existing temporary/permanent device from the authenticated Devices dashboard before reusing its slot.

The owner mobile token is stored encrypted using Android Keystore. A copied website login session alone cannot create further device pairing codes after the owner mobile is registered.

## Current limitations

- Private VPN-only networking has not yet been configured. The development backend is still reached over HTTPS; device identity and owner approval are enforced independently of source IP. Do not treat this as a private-network-only deployment yet.
- Background sync uses WorkManager with network-connected constraints and a 15-minute periodic interval; Android may defer it due to Doze, battery optimisation, or OS scheduling. It is not a real-time/always-on connection.
- Remote-operation polling runs only while the app is foregrounded and only in an APK built with `-PjarvisAndroidRemoteExecution=true`. The local executor is restricted to read-only `device.status` and `apps.list`; it revalidates the device identity, platform, structured arguments, expiry, lease, and fresh capability grant before acknowledging a result.

- Voice input is activated by tapping the microphone; always-on wake-word listening is not included in this first build.
- Speech recognition availability and Tamil voice quality depend on the Android device's installed speech and TTS services.
- AI replies require the existing Render backend and its configured Groq quota.
- Android app and backend must use the same existing JARVIS account/PIN.

No backend files, Render settings, database records, or the `main` branch are changed by this Android client.
