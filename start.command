#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PORT="${1:-8080}"
URL="http://127.0.0.1:${PORT}/"
echo "Starting Armored Core Web Demo at ${URL}"
(sleep 1 && open "${URL}" 2>/dev/null || true) &
exec python3 server.py --host 127.0.0.1 --port "${PORT}"
