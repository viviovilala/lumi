#!/usr/bin/env bash
# Build and start the studio on the LXC.
#
# Deliberately narrow: it validates the environment, builds, and brings up the
# two core services. It never edits .env, never changes the port binding and
# never touches host security settings. Every published port stays on
# 127.0.0.1 (see compose.yaml).
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "deploy: $*" >&2; exit 1; }

command -v docker >/dev/null || die "Docker is not installed"
docker info >/dev/null 2>&1 || die "Docker daemon is not reachable"
docker compose version >/dev/null || die "Docker Compose v2 is required"

[[ -f .env ]] || die "missing .env — run: bash scripts/init-env.sh"

TOKEN="$(sed -n 's/^STUDIO_API_TOKEN=//p' .env | head -1)"
[[ -n "$TOKEN" ]] || die "STUDIO_API_TOKEN is empty in .env"
[[ ${#TOKEN} -ge 24 ]] || die "STUDIO_API_TOKEN must be at least 24 characters"

# Refuse a .env that anyone else can read.
PERM="$(stat -c '%a' .env 2>/dev/null || echo '')"
if [[ -n "$PERM" && "${PERM: -2}" != "00" ]]; then
  die ".env is mode $PERM; run: chmod 600 .env"
fi

# The API must not be published beyond loopback.
if ! grep -qE '^\s*-\s*"127\.0\.0\.1:\$\{STUDIO_PORT' compose.yaml; then
  die "compose.yaml no longer binds the API to 127.0.0.1; refusing to deploy"
fi

PORT="$(sed -n 's/^STUDIO_PORT=//p' .env | head -1)"
PORT="${PORT:-8080}"
if ss -ltn 2>/dev/null | grep -q "127.0.0.1:${PORT} " ; then
  echo "deploy: port ${PORT} is already in use on this host" >&2
  echo "        choose another STUDIO_PORT in .env" >&2
  exit 1
fi

echo "==> building image"
docker compose build

echo "==> starting api + worker"
docker compose up -d api worker

echo "==> waiting for the API healthcheck (max 120s)"
for _ in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
    echo "==> API healthy on 127.0.0.1:${PORT}"
    docker compose ps
    cat <<EOF

Next steps:
  1. Verify the stack:  bash scripts/health-check.sh
  2. Render a real job: bash scripts/smoke.sh
  3. From your workstation: ssh -N -L ${PORT}:127.0.0.1:${PORT} USER@LXC_IP

The API is bound to 127.0.0.1 only. Do not change that binding.
EOF
    exit 0
  fi
  sleep 3
done

docker compose logs --tail=40 api >&2
die "API did not become healthy within 120s"
