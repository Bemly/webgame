#!/usr/bin/env bash
# 本地预览：HTTPS + Range，手机可直连同一局域网。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${1:-8123}"

if [[ ! -f "$HERE/static/game.spk" ]]; then
  echo "错误：缺少 static/game.spk，请先运行 tools/pack_game.py 打包（见 README）" >&2
  exit 1
fi

if [[ ! -f "$HERE/.certs/server.crt" || ! -f "$HERE/.certs/server.key" ]]; then
  echo "错误：缺少 HTTPS 证书，先运行：scripts/gen-cert.sh" >&2
  exit 1
fi

exec python3 "$HERE/server.py" "$PORT"
