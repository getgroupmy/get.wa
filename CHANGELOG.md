# GET.WA changelog

## Unreleased
- Moved CI verification from a self-hosted runner to GitHub-hosted Ubuntu runners using the preinstalled Android SDK.
- Documented the CI workflow and the linked connector tests in the README.
- Fixed the Android versionCode assignment that stopped Gradle from configuring the debug build.
- Run CI verification on pull requests targeting main.
- Enabled the Gradle dependency cache in CI to reduce Maven Central downloads and rate-limit failures.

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
