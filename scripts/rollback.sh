#!/usr/bin/env bash
# Roll back to a previous release tree.
#
# scripts/update.sh keeps the tree it replaced as <root>.previous-<stamp>. This
# script swaps such a tree back in, rebuilds and restarts. The database is NOT
# rolled back automatically: schema changes are additive, so an older tree keeps
# working with a newer database. If you also need the data rolled back, restore a
# backup with scripts/restore.sh after this finishes.
#
#   bash scripts/rollback.sh ../hau-ai-video-studio.previous-20261226-101500
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "rollback: $*" >&2; exit 1; }

TARGET="${1:-}"
if [[ -z "$TARGET" ]]; then
  echo "rollback: usage: bash scripts/rollback.sh <previous-tree>" >&2
  echo >&2
  echo "Available previous trees:" >&2
  # shellcheck disable=SC2012
  ls -1dt "$(pwd).previous-"* 2>/dev/null | head -10 >&2 || echo "  (none found)" >&2
  exit 1
fi

[[ -d "$TARGET" ]] || die "not a directory: $TARGET"
TARGET="$(cd "$TARGET" && pwd)"
ROOT="$(pwd)"
[[ -f "$TARGET/compose.yaml" ]] || die "$TARGET does not look like a release tree"
[[ "$TARGET" != "$ROOT" ]] || die "target is the current directory"

echo "==> stopping the current stack"
docker compose stop worker >/dev/null 2>&1 || true
docker compose stop api    >/dev/null 2>&1 || true

STAMP="$(date +%Y%m%d-%H%M%S)"
ASIDE="${ROOT}.rolledback-${STAMP}"

echo "==> keeping the current tree at $ASIDE"
cp -a "$ROOT" "$ASIDE"

echo "==> restoring files from $TARGET"
for item in studio automation scripts docs tests examples compose.yaml \
            compose.automation.yaml Dockerfile requirements.txt \
            requirements-dev.txt requirements-mcp.txt README.md pyproject.toml \
            .dockerignore .env.example; do
  if [[ -e "$TARGET/$item" ]]; then
    rm -rf "${ROOT:?}/$item"
    cp -a "$TARGET/$item" "$ROOT/$item"
  fi
done

echo "==> rebuilding and restarting"
docker compose build
docker compose up -d api worker

PORT="$(sed -n 's/^STUDIO_PORT=//p' .env | head -1)"; PORT="${PORT:-8080}"
for _ in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
    echo "==> rollback complete; API healthy on 127.0.0.1:${PORT}"
    echo "    the tree you rolled back FROM is at: $ASIDE"
    echo "    note: the database was not rolled back (schema changes are additive)"
    exit 0
  fi
  sleep 3
done

die "API did not become healthy after the rollback; current tree kept at $ASIDE"
