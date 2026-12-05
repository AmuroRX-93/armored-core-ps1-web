#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PORT="${1:-8080}"
echo "Starting Armored Core 1 Web Demo on http://127.0.0.1:${PORT}/"
exec python3 server.py --host 127.0.0.1 --port "${PORT}"
