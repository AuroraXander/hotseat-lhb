#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "需要 Python 3.9+"; exit 1
fi

python3 - <<'EOF' 2>/dev/null || python3 -m pip install -r requirements.txt
import flask, requests
EOF

echo "HotSeat → http://127.0.0.1:5173"
exec python3 app.py "$@"