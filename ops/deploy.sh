#!/bin/sh
# Run inside a dedicated checkout on the Mac hosting GET.WA.
set -eu
umask 077
cd "$(dirname "$0")/.."
for tool in python3 docker git curl; do
  command -v "$tool" >/dev/null || { echo "Missing $tool"; exit 1; }
done
docker info >/dev/null
docker compose version >/dev/null
test -z "$(git status --porcelain)" || { echo "Deployment checkout has local changes"; exit 1; }
if [ ! -f .env ]; then
  if docker volume inspect get-wa_queue >/dev/null 2>&1; then
    echo 'Existing GET.WA data found. Restore the original .env before deploying.'
    exit 1
  fi
  python3 setup_keys.py
fi
mkdir -p apk backups
python3 - <<'PY'
import os,secrets
from pathlib import Path
p=Path('.env')
entries=dict(l.split('=',1) for l in p.read_text().splitlines() if '=' in l and not l.startswith('#'))
for key in ['APP_KEY','ADMIN_KEY','DATA_KEY','PHONE_KEYS']:
    if not entries.get(key):
        raise SystemExit('Missing '+key+' in existing .env')
if 'MANAGER_KEY' not in entries:
    with p.open('a') as f:
        f.write('\nMANAGER_KEY='+secrets.token_hex(32)+'\n')
elif not entries['MANAGER_KEY']:
    raise SystemExit('Empty MANAGER_KEY')
path=os.getenv('BACKUP_PATH') or entries.get('BACKUP_PATH','').strip('"').strip("'")
if path and not Path(path).is_dir():
    raise SystemExit('Mount BACKUP_PATH before deployment')
PY
docker compose config --quiet
if [ -n "$(docker compose ps -q gateway)" ]; then
  sh ops/backup.sh
else
  python3 - <<'PY'
import socket
with socket.socket() as s:
    s.bind(('127.0.0.1',8765))
PY
fi
docker compose up -d --build --wait --wait-timeout 120
curl --fail --silent --show-error http://127.0.0.1:8765/health |
  python3 -c 'import json,sys,pathlib; r=json.load(sys.stdin); sys.exit(0 if r.get("version")==pathlib.Path("VERSION").read_text().strip() and r.get("status")=="ok" else 1)'
echo 'GET.WA is healthy on loopback. Starting the foreground host manager.'
exec sh ops/start.sh
