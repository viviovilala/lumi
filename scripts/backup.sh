#!/usr/bin/env bash
# Back up the studio: database, uploads and rendered artifacts.
#
# The worker is stopped first so no SQLite writer is active, and the database is
# copied with sqlite3's online backup API rather than a raw file copy, which
# could capture a torn WAL. The worker is always restarted, including on error.
#
#   bash scripts/backup.sh [destination-dir]
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "backup: $*" >&2; exit 1; }

DEST="${1:-/var/backups/hau-studio}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="${DEST}/${STAMP}"

[[ -f .env ]] || die "missing .env"
mkdir -p "$OUT" || die "cannot create $OUT"

WORKER_WAS_RUNNING=false
if docker compose ps --status running --services 2>/dev/null | grep -qx worker; then
  WORKER_WAS_RUNNING=true
fi

restore_worker() {
  if [[ "$WORKER_WAS_RUNNING" == "true" ]]; then
    echo "==> restarting worker"
    docker compose start worker >/dev/null 2>&1 || \
      echo "backup: warning: could not restart the worker" >&2
  fi
}
trap restore_worker EXIT

echo "==> stopping the worker (no SQLite writer during backup)"
docker compose stop worker >/dev/null 2>&1 || true

echo "==> copying the database"
# /data/backup.sqlite3 is a scratch file inside the volume; it is removed after
# the copy so the container does not accumulate stale backups.
# MSYS_NO_PATHCONV=1 stops Git Bash on Windows rewriting /data/... into a host
# path before docker sees it; on a Linux host the variable is simply ignored.
msys() { MSYS_NO_PATHCONV=1 "$@"; }

msys docker compose exec -T api sh -c \
  'sqlite3 /data/jobs.sqlite3 ".backup /data/backup.sqlite3"' \
  || die "sqlite3 backup failed inside the container"

# Integrity-check the snapshot in place. The container always has sqlite3 while
# the host often does not, and checking the copy we are about to archive is the
# only useful moment to do it.
echo "==> verifying the database snapshot"
RESULT="$(msys docker compose exec -T api sqlite3 /data/backup.sqlite3 'PRAGMA integrity_check;' 2>&1 | tr -d '\r' || true)"
[[ "$RESULT" == "ok" ]] || die "database snapshot failed integrity_check: ${RESULT:-no output}"

docker compose cp api:/data/backup.sqlite3 "${OUT}/jobs.sqlite3" \
  || die "could not copy the database out"
docker compose exec -T api sh -c 'rm -f /data/backup.sqlite3' || true

echo "==> copying uploads and artifacts"
docker compose cp api:/data/assets   "${OUT}/assets"    2>/dev/null || mkdir -p "${OUT}/assets"
docker compose cp api:/data/artifacts "${OUT}/artifacts" 2>/dev/null || mkdir -p "${OUT}/artifacts"

printf '%s\n' \
  "created=$(date -Is)" \
  "host=$(hostname)" \
  "api_version=$(sed -n 's/^API_VERSION = //p' studio/config.py 2>/dev/null | tr -d '\"'"'"' ')" \
  > "${OUT}/backup.meta"

tar -C "$OUT" -czf "${OUT}.tar.gz" . && rm -rf "$OUT"

echo "==> backup complete: ${OUT}.tar.gz"
du -h "${OUT}.tar.gz"
