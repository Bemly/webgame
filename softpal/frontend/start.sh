#!/usr/bin/env bash
# 本地预览纯静态版：不读游戏目录，只服务 web/ 里已打包好的资源。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${1:-8123}"

if [[ ! -f "$HERE/static/game.spk" ]]; then
  echo "错误：缺少 static/game.spk，请先运行 tools/pack_game.py 打包（见 README）" >&2
  exit 1
fi

echo "打开浏览器访问：http://127.0.0.1:$PORT/"
exec python3 "$HERE/server.py" "$PORT"
