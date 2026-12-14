#!/usr/bin/env bash
# 启动 .xip 单文件部署（引擎外置共用，两作共用一个端口）
#   ./start_xip.sh          -> http://127.0.0.1:8790/
#   ./start_xip.sh 9000     -> http://127.0.0.1:9000/
# 端口转发/局域网访问记得用支持 Range 的服务器（本脚本用的是 urge/server.py，自带 206）。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PORT="${1:-8790}"

if [[ ! -f "$ROOT/dist-pak/sw.js" ]]; then
  echo "dist-pak 还没生成，先跑: python3 tools/pack_xip.py" >&2
  exit 1
fi

echo "Serving $ROOT/dist-pak on http://127.0.0.1:${PORT}/"
exec python3 "$ROOT/urge/server.py" \
  --host 127.0.0.1 \
  --port "$PORT" \
  --web "$ROOT/dist-pak" \
  --assets "$ROOT/games/bs1-staged"
