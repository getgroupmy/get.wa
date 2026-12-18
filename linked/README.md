# GET.WA linked inbox on macOS

An optional, unofficial WhatsApp Web client for one business account you administer. No Meta Cloud API token is needed. WhatsApp Web access may break or the account may be restricted. Use a test business number first. A linked session has broad account access even though this connector only imports incoming direct chats. Do not link a personal phone.

## One-time enrollment

1. Use the same Mac user that runs the standalone gateway. Install Google Chrome in Applications and Node.js 24. Keep FileVault enabled. Use a dedicated macOS account with limited access. The gateway must already be running on loopback port 8765.
2. Run `sh linked/install.sh` from the checkout. Enter the approved business number with country code, digits only. This provisions LINK_NUMBER and a separate random LINK_KEY, writes a per-user LaunchAgent and rebuilds the Compose services. The gateway may briefly restart. The connector receives no admin or Meta token.
3. In /admin sign in as owner. Open Linked device, check the number suffix and choose Enable sync.
4. Run `node linked/bridge.cjs --pair` in a private interactive Mac session. In WhatsApp Business on the authorized phone choose Linked devices and Link a device. Scan only the QR in the local WhatsApp Web Chrome window. Do not forward or screenshot the QR. Check the linked session in the phone and wait for Connected in GET.WA.
5. Send a test message from a separate authorized test number. Refresh Inbox and check the linked source. Stop the foreground connector with Control-C after the pending count is zero. Do not log out in WhatsApp.
6. Start the background LaunchAgent with the command below. It uses the saved profile after user login. It does not run before the Mac is unlocked.

```sh
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/my.get.wa.linked.plist"
```

Verify reconnect after restarting the Mac and logging in. Recheck Inbox with a fresh message and confirm the pending count returns to zero. If pairing is needed again, first stop the agent with `launchctl bootout "gui/$(id -u)/my.get.wa.linked"`. Use the same checkout path and user. Repeat the foreground pairing and bootstrap. Never run two clients on one profile. Rerun installation after changing Node paths or the dependency lockfile, with the agent stopped.

## Operations and limits

- Pausing blocks imports immediately on the server and closes the browser on the next poll. Unacknowledged items are retained for resume. Logout requests browser logout and clears pending items on success. If the Mac is offline or logout fails, revoke directly in WhatsApp Business under Linked devices. Always check revocation on the phone. Existing inbox records remain subject to normal retention.
- On restart the connector checks up to 50 recent incoming messages per direct conversation since enabled. Long outages, missing Web history, muted or disappearing content, edits and deletions may cause gaps. It cannot guarantee a complete archive. Use reviewed transcript import for older records. The connector does not send messages or download attachments. It includes text and supported captions, with type-only markers for other supported media. Group chats, status updates and broadcasts are excluded. Opaque WhatsApp LIDs are not used as phone numbers.
- The encrypted retry queue retains unacknowledged messages for up to seven days during active processing. Treat the whole ~/Library/Application Support/GET.WA/linked directory as sensitive. The AES key and browser profile reside there under Mac account permissions. Do not sync this folder to shared storage. The inbox uses existing server encryption, retention and INBOX_CLIENT permissions. Replayed linked IDs are deduplicated while retained. Avoid running Meta capture and linked capture for the same number because IDs may differ.
- The separate Connector status reports gateway heartbeats and client lifecycle, not guaranteed provider delivery. If stuck, check Chrome, the private local gateway and the phone's linked-device list. Review dependency updates before rollout. The lockfile overrides Puppeteer for dependency security. Run npm ci with optional packages omitted and installation scripts disabled. Chrome is supplied by the Mac.
