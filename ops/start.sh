#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export MANAGER_KEY="$(sed -n 's/^MANAGER_KEY=//p' .env)"
test -n "$MANAGER_KEY" || { echo 'Missing MANAGER_KEY'; exit 1; }
# Optional: read the Android signing password from the macOS login Keychain instead of a plain-text setting.
if [ -z "${WA_SIGN_PASSWORD:-}" ] && command -v security >/dev/null 2>&1 &&
   WA_SIGN_PASSWORD="$(security find-generic-password -s get-wa-android-signing -w 2>/dev/null)"; then
  export WA_SIGN_PASSWORD
  export WA_SIGN_STORE="${WA_SIGN_STORE:-$WA_SIGN_PASSWORD}"
fi
exec python3 ops/manager.py
