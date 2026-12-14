#!/usr/bin/env bash
# 启动 .xip 单文件版（QPK2 单包 + Service Worker，目标浏览器 Firefox 137+ / Zen）
#   ./start_xip.sh          -> http://127.0.0.1:8791/
#   ./start_xip.sh 9000     -> http://127.0.0.1:9000/
# 局域网/手机要 Service Worker 得走 HTTPS：
#   python3 web/server.py --host 0.0.0.0 --port 8791 --https --dir dist-pak
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PORT="${1:-8791}"

if [[ ! -f "$ROOT/dist-pak/eaglercraft.xip" || ! -f "$ROOT/dist-pak/sw.js" ]]; then
  echo "dist-pak 还没生成，先跑: python3 tools/pack_xip.py" >&2
  exit 1
fi

echo "Serving $ROOT/dist-pak on http://127.0.0.1:${PORT}/"
exec python3 "$ROOT/web/server.py" --host 127.0.0.1 --port "$PORT" --dir "$ROOT/dist-pak"
