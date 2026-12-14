#!/usr/bin/env bash
# Queens Casino 浏览器版一键启动脚本（默认监听 0.0.0.0:8080）。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DIST_DIR="$PROJECT_DIR/dist"

# 兼容直接传入端口号（如 ./web/start.sh 9000）或标准参数（--port / --host / --dir）
ARGS=()
if [[ $# -ge 1 && "$1" =~ ^[0-9]+$ ]]; then
  ARGS+=(--port "$1")
  shift
fi
if [[ $# -gt 0 ]]; then
  ARGS+=("$@")
fi

# 检查构建产物是否存在；不存在则自动尝试构建
if [[ ! -f "$DIST_DIR/index.html" ]]; then
  if [[ -f "$PROJECT_DIR/tools/build_web.py" ]]; then
    echo "[queens-web] 未检测到 dist/index.html，正在自动执行构建..."
    python3 "$PROJECT_DIR/tools/build_web.py"
  else
    echo "[queens-web] 错误：未检测到 $DIST_DIR/index.html，请先运行 python3 tools/build_web.py" >&2
    exit 1
  fi
fi

exec python3 "$SCRIPT_DIR/server.py" "${ARGS[@]}"
