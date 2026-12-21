# GET.WA

Standalone WhatsApp Business gateway. [Changelog](CHANGELOG.md) · [Host manager](ops/manager.py) · [Android source](android/src/main)

**Pilot status.** The phone route opens a draft on Android. A person taps Send and reports the outcome. The Android application cannot confirm delivery, read conversations or silently send messages. Use the optional Meta Cloud API for unattended sends, inbound webhooks, authentication templates and receipts. There is no dependency on GET.SMS or GET.RIDE.

## Automatic linked-device inbox (optional)

[Mac pairing and background setup](linked/README.md) · No Meta Cloud API credentials required. An owner enables the unofficial linked client and scans a local QR once. The connector imports incoming direct chats into the shared inbox while running. The linked session is separate from Android preview review, Meta Coexistence and outbound sending. Check account restrictions and pilot on a dedicated test number.

## Inbox synchronization

All sources share the encrypted inbox and the configured INBOX_CLIENT. Owner and operator accounts can read messages. Use a dedicated business phone and only authorized conversations. A worker prunes inbox rows 30 days after ingestion, including historical imports. Backups may retain data longer. Avoid importing secrets. The server does not read the WhatsApp database.

- **Live Meta messages.** Configure the Meta integration below. Subscribe to messages and, for eligible Coexistence accounts, smb_message_echoes and history. Confirm the callback signature and phone ID in staging. Incoming messages emit received events. Outgoing app messages emit echo events. The receiver stores the supplied metadata. It does not fetch media binaries.
- **Meta history.** Complete Business App Coexistence onboarding and authorize history sharing before setting META_COEXISTENCE=1. Recreate the gateway. In Inbox, the owner can request history once using the configured number. This sends a Graph smb_app_data request. Monitor the request ID, latest phase, chunk and progress. The provider controls availability, timing and coverage. A request ID alone does not establish completion. Do not repeat uncertain requests. After checking provider state, an administrator can clear the history_request management row offline if the provider confirms a new request is appropriate. Use a separate instance for another business number.
- **Phone without Meta.** In a paired Android build select Review business messages. Android notification access is broad. Grant it only on a dedicated device. Select at most 25 visible WhatsApp Business previews and review the destination before approving upload. Names, text and timestamps are submitted only for selected previews. Hidden, dismissed or suppressed notifications may be missing. A preview is not a verified sender. Revoke notification access in Android settings to disconnect. Paused or revoked devices cannot import. The existing scheduled heartbeat never uploads text.
- **Historical text without Meta.** Export one authorized WhatsApp chat without media. On the owner inbox use Import a WhatsApp text export. Select a UTF-8 .txt file below 4 MB, use a unique chat label, remove sensitive text and confirm. The parser splits common numeric date formats and keeps original timestamps and multiline text. Unsupported entries may be grouped. Split oversized entries before upload. Repeating identical lines under the same label collapses duplicates. Attachments are not recovered. No archive events are sent to live automation.
- **Retrieval.** Use GET /v1/inbox with X-API-Key, then pass the last ID as URL-encoded before_id for the next page in ingestion order. Restart if the cursor expired. The console groups by peer and sorts dated messages within loaded pages. Preview and archive threads are separate and cannot be used for automatic replies. Meta message IDs deduplicate retries across Meta sources. Imports and phone previews use separate identifiers, so the same text from different sources may appear twice.

## Deploy on a dedicated Mac

After cloning, run `sh ops/deploy.sh` from a clean deployment checkout with Docker running. It checks the local port for first startup, preserves existing credentials, snapshots a running compatible gateway, starts Compose, checks the version, and runs one manager in the foreground. Stop an existing manager first. Use a supervisor to restart it after reboot. For older installations without backup.py, back up manually before migrating. Set signing and backup configuration below before starting the manager. The script cannot provision external DNS, tunnel credentials or NAS mounts.

## Console and phone behavior

- Overview shows all-time totals, a 24-hour breakdown by application, transport and state, and recent heartbeat transitions. The worker checks once a minute. A gap of 30 minutes triggers device_stale and a new heartbeat triggers device_recent. These events also go to the default app hook with the device identifier. A delayed heartbeat alone cannot prove a phone is disconnected.
- After pairing, Android 8.1+ users may opt into sharing the count of active WhatsApp Business message notifications. Android notification access is broad. Use dedicated phones only. Count sharing sends no names or message text. The separate Review action below requires manual approval. Counts can differ from unread messages. Disable sharing and revoke access in system settings to stop. For live incoming conversations use the linked connector or signed Meta webhook.
- Inbox groups the last 100 inbound events by sender. Reply opens Send with that number. Check the route before confirming. The default phone route opens a draft. Console sends use the default application and its quota. The worker sends cloud replies only if configured.
- The phone queue gives a connected, unpaused and less busy device with at least 15% battery a ten-second head start based on jobs created in the last hour. Other eligible phones may then claim the job. Targeted and already claimed jobs do not move. Use a new reference only after verifying chat history.

## Manual install on a dedicated Mac checkout

Requires Python 3.12, Git and Docker Compose. For a new installation:

```sh
git clone https://github.com/getgroupmy/get.wa.git
cd get.wa
umask 077
python3 setup_keys.py
mkdir -p apk backups
docker compose up -d --build
curl -f http://127.0.0.1:8765/health
```

Keep .env off Git and in a secure backup. The generator will not overwrite it. For an existing pilot, save a consistent database copy first, keep all existing keys and the same Compose project/volume, and append MANAGER_KEY as a new random 64-character hex value. Schema migration runs on first database access. SQLite runs locally. Make sure UID 10001 can write the backup mount. Never run compose down -v on live data.

Use private TLS with an authenticated network or VPN for the console, phone and clients. Port 8765 binds only to loopback. Limit request sizes and rates at the proxy. Do not log credentials, query strings or request bodies. Only /meta should be reachable from Meta. [Tunnel sample](ops/cloudflared.example.yml) is a template, not an active tunnel. Set a separate private origin for the phone. Preserve authentication headers and disable caching.

## Operator guide

- /admin accepts a username and password, or ADMIN_KEY or a staff key. Under Apps & users the owner adds console sign-ins with the role owner, operator or viewer and a password of at least 12 characters. Passwords are stored as salted scrypt hashes. Sessions last 7 days, survive page reloads in the same browser, and end on sign-out, password or role change, or revocation. The admin key is never stored in the browser. Five wrong passwords lock a username for 15 minutes. ADMIN_KEY always works for recovery. The owner issues app, operator and viewer keys and single-use phone QR codes. Copy new keys immediately. Viewers see queue metadata. Operators can also pause, cancel and read the shared inbox. Owners manage access and releases. Use a fresh app name after revocation. Cancel queued work separately when revoking an app. Rotate bootstrap credentials via .env and recreate containers. Revoking a device cannot retract a draft.
- / is the fallback web client for PHONE_KEYS (comma-separated distinct random keys). /docs lists the API. Keep each phone key on one device only.
- In App builds, build and download debug for trials or publish a signed release for paired devices. Install on a dedicated Android phone with WhatsApp Business, scan the pairing QR within five minutes, check the origin, then claim a message. Verify chat history before opening a resumed draft. After sending, record the outcome. The scheduled heartbeat resumes after reboot subject to Android scheduling and battery restrictions. No background send.
- Any eligible phone may pull the next job. Use device_id to restrict it. Unclaimed jobs remain available if a phone goes offline. Claimed drafts stay bound until report or expiry to avoid duplicate sends. Paused phones can report. Expiry cannot recall an opened draft. Recent heartbeat means within 30 minutes.
- Use opaque references. Metadata persists. Terminal jobs drop the encrypted payload. The worker deletes inbox content and events after 30 days. Backup copies may retain older content. Audit is local and mutable.

## API

Send X-API-Key with each request. The bootstrap key belongs to default. Set DEFAULT_QUOTA for its rolling 24-hour limit (10000 by default). Other apps have individual quotas. A reference is reserved within one app even after completion.

```sh
curl http://127.0.0.1:8765/v1/messages -H "X-API-Key: $APP_KEY" -H 'Content-Type: application/json' \
  -d '{"to":"+60123456789","body":"Your driver has arrived.","external_ref":"ride-1042-arrival"}'
```

Use a consenting test recipient. GET /v1/messages/{id} returns scoped status. POST /v1/messages/batch accepts a JSON array of 1–100 messages atomically. Set ttl_minutes (1–1440), channel (support or transactional) and route (phone or cloud). For cloud media include media (image, document or video), media_url (HTTPS) and body caption. For approved templates pass template, language, parameters (body strings) and body as a local description. Only use free-form messages in permitted conversations.

## Optional Meta integration

Add META_TOKEN, META_PHONE_ID, META_VERSION (supported vNN.N), META_SECRET (app secret), META_VERIFY (random verification token), INBOX_CLIENT (one application name, default default), OTP_TEMPLATE and OTP_LANGUAGE to .env. Set the Meta callback URL to the public HTTPS /meta and subscribe the business account to messages. Use an approved authentication template with one body parameter and copy-code URL button. Recreate gateway and worker after changes. Cloud jobs are never claimed by phones. The worker retries connection failures and HTTP 429 up to three total attempts. Ambiguous outcomes become uncertain and require review. No automatic cross-channel resend.

POST /v1/otp accepts {"to":"+60123456789"}. POST /v1/otp/verify accepts {"id":"returned-id","code":"123456"}. Five attempts, five minutes, one use. Bind IDs to user sessions in the calling application. The queue temporarily contains encrypted codes. Verification uses a keyed digest. GET /v1/inbox returns up to 100 messages per page for the configured inbox client only. One shared sending number per instance.

For outbound event notifications set HOOKS in .env as single-quoted JSON mapping application names to {"url":"https://example.org/events","secret":"at-least-32-random-characters-here"}. Configure only trusted endpoints. Verify X-GetWA-Signature against sha256= plus hex HMAC-SHA256 over X-GetWA-Timestamp, a dot and the raw body. Reject stale timestamps, deduplicate event_id and tolerate out-of-order delivery. Six attempts within 24 hours. Remove hooks when retiring clients. No message bodies in notifications.

## Changelog, update checks and auto-update

Run one host manager outside Docker from a dedicated, clean, disposable deployment clone. Keep credentials, keystores and backups outside tracked files. The manager needs Git origin access, Docker and the local gateway. Run under a supervised service with restart on failure. The browser never receives host credentials or Docker socket access.

```sh
export WA_SIGNER=YOUR_TRUSTED_GPG_SIGNING_SUBKEY_FINGERPRINT
export WA_DAILY_BACKUP=1
sh ops/start.sh
```

Import the trusted public signing key into the host keyring first. Alternatively set WA_ALLOWED_SIGNERS to an absolute OpenSSH allowed signers file outside the clone, containing only the trusted release key under the principal get-wa-release (for example, get-wa-release ssh-ed25519 followed by the public key material). This takes precedence over WA_SIGNER. Use Git SSH signed annotated tags with that key. The owner can request a check, install or enable automatic updates under Changelog & updates. Requests are asynchronous. Manager polling is about 10 seconds and stable tag checks run every six hours. Check now reports whether a newer verified release exists without moving that schedule. With auto-update on, a release found by Check now installs on the next poll. The panel shows the next automatic check. Auto-update defaults off. A check lists the highest numeric vX.Y.Z remote tag. Installation requires a newer signed annotated tag from the pinned signer, matching VERSION and a descendant commit. Commit VERSION and CHANGELOG.md before tagging. Avoid automatic updates across incompatible schema changes. A failed health check switches back to the prior commit and rebuilds. Database rollback is manual to protect newer messages. If rollback fails stop traffic, inspect logs and restore from a verified snapshot. The manager switches to detached HEAD. Never use a development checkout.

Set BACKUP_PATH in .env to a mounted and writable encrypted Synology directory or sync local snapshots separately. Check the mount and arrange retention. Run sh ops/backup.sh for an immediate copy. Test restore on an isolated volume with the original DATA_KEY before relying on it. Stop both services before replacing a database and preserve the current volume separately.

## Android builds

Install JDK 17, Gradle 8.9 and Android SDK 35 with accepted licenses, ANDROID_HOME and JAVA_HOME. Use gradle -p android assembleDebug or the owner dashboard. Debug builds have an independent application ID. For signed builds provide WA_SIGN_FILE (absolute keystore path), WA_SIGN_STORE, WA_SIGN_ALIAS and WA_SIGN_PASSWORD to the manager via a secure launcher. On macOS, ops/start.sh can instead read the password from the login Keychain item get-wa-android-signing and use it for WA_SIGN_STORE too when that is unset. When the manager runs under launchd, also pass JAVA_HOME, ANDROID_HOME and a PATH containing gradle. A failed build or update shows its reason in the console, without credentials. Back up signing credentials outside the repository. The owner publishing action builds the checked-out revision locally, replaces the signed APK under apk/ and advertises the build code on heartbeat. Reuse the same signing key. The release client checks at launch and on demand, downloads via authenticated /app, and opens Android's installer with user approval. Debug APKs are owner-only. Do not install debug builds on production phones.

## Validation

Use python3 -m venv .venv, install requirements.txt in it, then run python -m unittest -v. For the linked connector, run npm ci --ignore-scripts --omit=optional --no-fund and node --test test.cjs lifecycle.test.cjs in linked/ with Node 22.14 or later. Tests use temporary databases, mocked Meta calls and simulated host operations. Verify real Android pairing, both WhatsApp packages, interrupted handoff, reboot, signed upgrade, webhook challenge, test-number delivery, backup restore and rollback in staging.

[GitHub Actions verification](.github/workflows/verify.yml) runs on GitHub-hosted Ubuntu runners for pushes to main, pull requests targeting main and manual dispatch. Pull requests from forks get a read-only token and no secrets. It runs the server tests, the linked connector tests and an Android debug build with JDK 17, Gradle 8.9 and the runner's preinstalled Android SDK 35, then keeps the debug APK as a workflow artifact for three days. Gradle caches downloaded dependencies between runs. Only main writes the cache; pull requests and other branches read it. It uses no repository secrets. Never add production keys, signing credentials or .env values to CI.
