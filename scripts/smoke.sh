#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Read only the generated token, never source arbitrary shell contents.
export STUDIO_API_TOKEN="$(sed -n 's/^STUDIO_API_TOKEN=//p' .env)"
export STUDIO_URL="http://127.0.0.1:$(sed -n 's/^STUDIO_PORT=//p' .env)"
python3 scripts/smoke.py
