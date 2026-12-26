#!/usr/bin/env bash
# Update an existing installation to a newer release archive.
#
# Order matters: the worker is stopped before the database is touched so no
# SQLite writer is active during the swap, and the old tree is archived first so
# the update can be rolled back (scripts/rollback.sh).
#
#   bash scripts/update.sh /path/to/Hau_AI_Video_Studio_v<new>.zip
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "update: $*" >&2; exit 1; }

ARCHIVE="${1:-}"
[[ -n "$ARCHIVE" ]] || die "usage: bash scripts/update.sh <release.zip>"
[[ -f "$ARCHIVE" ]] || die "archive not found: $ARCHIVE"
command -v unzip >/dev/null || die "unzip is required"

ROOT="$(pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="/var/backups/hau-studio"
PREV="${ROOT}.previous-${STAMP}"

echo "==> taking a pre-update backup"
bash scripts/backup.sh || die "backup failed; refusing to update"

echo "==> stopping the worker so no SQLite writer is active"
docker compose stop worker || true
docker compose stop api || true

echo "==> extracting $ARCHIVE"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
unzip -q "$ARCHIVE" -d "$TMP"

SRC="$(find "$TMP" -maxdepth 2 -name compose.yaml -printf '%h\n' | head -1)"
[[ -n "$SRC" ]] || die "archive does not contain compose.yaml"

echo "==> archiving the current tree to $PREV"
cp -a "$ROOT" "$PREV"

echo "==> applying the new release (keeping .env and data/)"
# Copy only tracked release content; never overwrite the operator's secrets.
# .dockerignore belongs here: if it were left behind, the build context would
# start including .env and data/ after an update. .env.example carries no secret
# (init-env.sh generates the real .env), so refreshing it is safe.
for item in studio automation scripts docs tests examples compose.yaml \
            compose.automation.yaml Dockerfile requirements.txt \
            requirements-dev.txt requirements-mcp.txt README.md pyproject.toml \
            .dockerignore .env.example; do
  if [[ -e "$SRC/$item" ]]; then
    rm -rf "${ROOT:?}/$item"
    cp -a "$SRC/$item" "$ROOT/$item"
  fi
done

echo "==> rebuilding and restarting"
docker compose build
docker compose up -d api worker

echo "==> waiting for the API healthcheck"
PORT="$(sed -n 's/^STUDIO_PORT=//p' .env | head -1)"; PORT="${PORT:-8080}"
for _ in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
    echo "==> updated and healthy"
    echo "    previous tree: $PREV"
    echo "    database:     $BACKUP_DIR (schema upgrades in place)"
    echo "    roll back:    bash scripts/rollback.sh $PREV"
    exit 0
  fi
  sleep 3
done

echo "update: API did not become healthy; the previous tree is at $PREV" >&2
echo "        run: bash scripts/rollback.sh $PREV" >&2
exit 1
