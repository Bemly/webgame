#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec python3 web/server.py --dir dist-pak --port "${1:-8792}"
