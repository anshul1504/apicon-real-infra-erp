# BridgeLink Android

Native Kotlin/Compose client with the BridgeLink brand UI. It includes a role dashboard, MB-02 approvals on phone, notifications, record search, email settings and QR scan. Native capture forms (MB-01/03/04/05/06/07/08) and the offline queue are pending.

## Build

Open this directory in Android Studio. Use JDK 17 and Android SDK 35 (min Android 8 / API 26).

```sh
./gradlew assembleDebug testDebugUnitTest lintDebug
```

Debug APK: `app/build/outputs/apk/debug/app-debug.apk`.

Default debug server is the host Mac via emulator: API `http://10.0.2.2:8000/api/v1/`, web `http://10.0.2.2:5173`.
Cleartext is allowed only for emulator loopback addresses in debug; release requires HTTPS.
For a physical device, use `adb reverse tcp:8000 tcp:8000` and `adb reverse tcp:5173 tcp:5173`, then build:

```sh
./gradlew assembleDebug -PapiBase=http://127.0.0.1:8000/api/v1/ -PwebBase=http://127.0.0.1:5173
```

No credentials are embedded. Use a registered demo email and the existing password/OTP flow. Sending an OTP sends an actual email with the configured backend mail service.

## Implemented

- Shared backend email/password, risk OTP, email-code login, resend cooldown, forgot/reset password.
- Poppins and Apicon theme; authorised entity/project/site picker and current-user approval summaries.
- Session tokens encrypted with an Android Keystore AES-GCM key in the app's non-backed-up directory. Passwords and OTPs are not persisted. Refresh rotation uses the backend session boundary.
- QR scan (Google Code Scanner), manual printed code, server validation, sign-in resume in memory for up to ten minutes. Only same-origin QR URLs are accepted.
- Role-filtered QR shortcuts; workflows open the external web ERP with its own authenticated browser session. Confirm site again in the browser before acting. Tokens are never placed in links.
- Local sign-out removes credentials even if server logout cannot be reached.

## Pending Phase A gates

- Room/SQLCipher per-account draft store, WorkManager dependency-aware queue, conflict/review UI, offline entitlement expiry and cached scopes.
- CameraX scanner and on-device OCR integration; current system scanner requires Google Play services and may download its module first. Manual code is the fallback.
- Server-issued opaque QR resume token and process-death resume. Current ten-minute handoff survives screen rotation, not process death.
- Release App Links: configure `-PappLinkHost=<approved-host> -PwebBase=https://<approved-host> -PapiBase=https://<approved-api>/api/v1/`. Placeholder `erp.apicon.in` is not deployed. Publish the signed release application's Digital Asset Links on the approved HTTPS domain and verify installed/uninstalled behavior. Do not publish debug signing fingerprints to production.
- Native transaction capture and live approval confirmation arrive with their module phases; current links open existing web flows.
- Full SRS Android acceptance: offline/retry/app kill, revoked scopes, expired sessions and device matrix.

Tests: `LinkPolicyTest` covers accepted same-origin codes and rejection of external origins, credentials, secret-bearing URLs and external action routes.

## Validation on 6 December 2026

- Debug APK assembled and installed on the local API 37 emulator.
- Three JVM tests and three instrumentation tests passed (auth navigation, external QR rejection, encrypted-vault round trip/corruption).
- `lintDebug`: zero errors; six library/target version warnings remain. Release readiness is not claimed.
- Login screen visually inspected. Successful OTP sign-in/reset end-to-end and offline queues remain unverified on device.
