#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
GAME="${1:-bs1}"        # bs1 | bs2
VARIANT="${2:-compressed}" # compressed | staged
PORT="${3:-}"

if [[ "$GAME" == "bs1" ]]; then
  PORT="${PORT:-8781}"
elif [[ "$GAME" == "bs2" ]]; then
  PORT="${PORT:-8782}"
else
  echo "Usage: $0 [bs1|bs2] [compressed|staged] [port]" >&2
  exit 1
fi

if [[ "$VARIANT" == "compressed" ]]; then
  ASSETS="$ROOT/games/${GAME}-compressed"
  MAPPING="$ROOT/urge/web/async_mapping_${GAME}_compressed.js"
else
  ASSETS="$ROOT/games/${GAME}-staged"
  MAPPING="$ROOT/urge/web/async_mapping_${GAME}.js"
fi

echo "Starting ${GAME} (${VARIANT}) on http://127.0.0.1:${PORT}/"
exec python3 "$ROOT/urge/server.py" \
  --host 127.0.0.1 \
  --port "$PORT" \
  --assets "$ASSETS" \
  --mapping "$MAPPING"
