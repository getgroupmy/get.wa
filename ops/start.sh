#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export MANAGER_KEY="$(sed -n 's/^MANAGER_KEY=//p' .env)"
test -n "$MANAGER_KEY" || { echo 'Missing MANAGER_KEY'; exit 1; }
exec python3 ops/manager.py
