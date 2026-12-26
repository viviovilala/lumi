#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v docker >/dev/null || { echo "Docker missing. Install using your distro's official docs first."; exit 1; }
docker info >/dev/null
docker compose version
test -f .env || { echo "Run bash scripts/init-env.sh first"; exit 1; }
docker compose config --quiet
echo "Available storage:"
df -h .
echo "Memory:"
free -h
echo "CPU:"
nproc
echo "Preflight OK. Does not change LXC permissions."
