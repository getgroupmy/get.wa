# GET.WA changelog

## 0.6.4 — 2026-12-21
- Fixed Download signed and Download debug failing with Unavailable for owners signed in with a username and password. The download checked the sign-in inside an open database transaction, which locked and returned HTTP 500 after 10 seconds. Phones and the admin key were not affected.
- Console errors without a message now include the HTTP status.
- No schema or linked connector changes. Updating from 0.6.3 needs no migration.

## 0.6.3 — 2026-12-21
- Show the reason for a failed build or update in the console, such as a missing signing setting or a missing gradle command, instead of only the error type.
- Read the Android signing password from the macOS login Keychain item get-wa-android-signing when WA_SIGN_PASSWORD is not set, both in ops/start.sh and in the host manager after a self-update. WA_SIGN_STORE defaults to the same password.
- No schema or linked connector changes. Updating from 0.6.2 needs no migration.

## 0.6.2 — 2026-12-21
- Check now reports whether a newer verified release is available instead of leaving the previous result on screen.
- Check now no longer postpones the six-hourly automatic check. With auto-update on, a release it finds installs on the next poll.
- The update panel shows when the next automatic check runs.
- No schema or linked connector changes. Updating from 0.6.1 needs no migration. The host manager restarts with the new behaviour after this update installs.

## 0.6.1 — 2026-12-21
- Kept console password sign-ins across page reloads, new tabs and browser restarts until the session ends or the user signs out. The admin key is never stored in the browser.
- Extended console password sessions from 12 hours to 7 days. Sessions created before updating keep their 12-hour expiry.
- Stopped signing the console out after a temporary connection or server error. Only an ended session returns to the sign-in screen.
- No schema or linked connector changes. Updating from 0.6.0 needs no migration.

## 0.6.0 — 2026-12-21
- Added username and password sign-in for the console. Owners add owner, operator and viewer sign-ins under Apps & users. Passwords are stored as salted scrypt hashes, sessions last 12 hours and five wrong passwords lock a username for 15 minutes.
- ADMIN_KEY and staff keys keep working. Sign in once with ADMIN_KEY after updating to add the first owner sign-in.
- Recorded the signed-in owner's name in the audit log instead of a generic owner label.
- Adds logins and sessions tables automatically on first access. No manual migration. Rolling back to 0.5.x leaves these tables unused.

## 0.5.1 — 2026-12-21
- Fixed the Android versionCode assignment that stopped Gradle from configuring debug and signed builds, including owner build actions run by the host manager.
- Moved CI verification to GitHub-hosted Ubuntu runners with the preinstalled Android SDK, ran it on pull requests targeting main and enabled the Gradle dependency cache.
- Documented the CI workflow and the linked connector tests in the README.
- No server, schema or linked connector changes. Updating from 0.5.0 needs no migration.

## 0.5.0 — 2026-12-18
- Added optional linked-device inbox sync for one authorized WhatsApp Business number on macOS.
- Added local QR enrollment, encrypted retry queue, limited reconnect recovery and owner controls for status, pause and logout.
- Kept the existing Android and Cloud API routes independent. Linked sync is off by default.

## 0.4.0 — 2026-12-18
- Added signed Coexistence history and outgoing app echo ingestion, an owner history request and inbox pagination.
- Added operator-reviewed Android preview uploads and owner-reviewed WhatsApp text imports. Background count sharing remains separate.
- Isolated unverified preview and archive labels from reply destinations.

## 0.3.0 — 2026-12-18
- Added console send and reply, grouped inbound messages, rolling 24-hour application statistics and heartbeat alerts.
- Added a ten-second preference for idle devices before unassigned work falls back to another eligible phone.
- Added optional Android notification counts and a host deployment script. CI remains self-hosted only.

## 0.2.0 — 2026-12-18
- Added a separate host manager for SSH or GPG verified upgrades, opt-in automatic upgrades, health rollback and local Android builds.
- Added Android pairing, heartbeat, draft handoff and installer prompts.
- Added application keys, scoped status, batching, device routing, message history and audit events.
- Added an optional Cloud API worker, signed callbacks, inbox and OTP verification.
- Existing application keys remain assigned to the default client. Back up the database and keys before upgrading.

## 0.1.0 — 2026-12-18
- Introduced the standalone encrypted queue, phone web client, Compose deployment and pause/cancel console.
