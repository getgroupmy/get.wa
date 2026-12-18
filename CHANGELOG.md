# GET.WA changelog

## 0.2.0 — 2026-12-18
- Added a separate host manager for SSH or GPG verified upgrades, opt-in automatic upgrades, health rollback and local Android builds.
- Added Android pairing, heartbeat, draft handoff and installer prompts.
- Added application keys, scoped status, batching, device routing, message history and audit events.
- Added an optional Cloud API worker, signed callbacks, inbox and OTP verification.
- Existing application keys remain assigned to the default client. Back up the database and keys before upgrading.

## 0.1.0 — 2026-12-18
- Introduced the standalone encrypted queue, phone web client, Compose deployment and pause/cancel console.
