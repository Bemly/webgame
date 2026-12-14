#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f web/Game.wasm ] || [ ! -f web/async_mapping.js ]; then
  python3 prepare.py
fi
exec python3 server.py --host 127.0.0.1 --port 8781 "$@"
