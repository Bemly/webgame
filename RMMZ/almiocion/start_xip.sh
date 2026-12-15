#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${1:-8796}"
exec python3 "$DIR/web/server.py" --dir "$DIR/dist-pak" --port "$PORT"
