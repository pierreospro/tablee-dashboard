#!/usr/bin/env bash
# Lance Tablée sur 127.0.0.1:8800 (API + page publique + dashboard connecté).
#   ./server/run.sh            # premier lancement : crée et remplit la base
#   PORT=8800 ./server/run.sh  # port personnalisé
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-python3}"
PORT="${PORT:-8800}"

if [ ! -f var/tablee.sqlite3 ]; then
  echo "Base absente : initialisation (server/seed_db.py)…"
  "$PY" server/seed_db.py
fi

exec "$PY" -m uvicorn server.app:app --host 127.0.0.1 --port "$PORT" --workers 1 --log-level info
