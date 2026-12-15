#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"

if [[ ! -f "$ROOT/vue/dist/index.html" ]]; then
  echo "[hub] 未检测到 vue/dist，正在构建前端..."
  (cd "$ROOT/vue" && npm run build)
fi

exec python3 "$ROOT/start_hub.py" "$@"
