#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
test "$(uname -s)" = Darwin || { echo 'Run on the GET.WA Mac'; exit 1; }
test -x '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' || { echo 'Install Google Chrome first'; exit 1; }
node -e "const [a,b]=process.versions.node.split('.').map(Number);if(a<22||(a===22&&b<14))process.exit(1)"
docker compose ps --status running --services | grep -qx gateway || { echo 'Deploy GET.WA first'; exit 1; }
(cd linked && npm ci --ignore-scripts --omit=optional --no-fund && node --test test.cjs lifecycle.test.cjs)
python3 linked/setup.py
docker compose up -d --build --wait gateway worker
echo 'In /admin open Linked device and enable sync. Then run node linked/bridge.cjs --pair'
