#!/usr/bin/env bash
# Restore a backup produced by scripts/backup.sh.
#
# Safety rules, in order:
#   1. Both the API and the worker are stopped, so no process holds a SQLite
#      connection while the database is replaced.
#   2. The current data is moved aside, not deleted. If the restore fails the
#      previous state is still on disk.
#   3. The archive is verified (integrity_check) before it is swapped in.
#
#   bash scripts/restore.sh /var/backups/hau-studio/20261226-101500.tar.gz
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "restore: $*" >&2; exit 1; }

ARCHIVE="${1:-}"
[[ -n "$ARCHIVE" ]] || die "usage: bash scripts/restore.sh <backup.tar.gz>"
[[ -f "$ARCHIVE" ]] || die "backup not found: $ARCHIVE"

if [[ "${HAU_RESTORE_CONFIRM:-}" != "yes" ]]; then
  cat >&2 <<EOF
restore: this REPLACES the current database, uploads and artifacts.
         Current data is moved aside, not deleted.
         Re-run with: HAU_RESTORE_CONFIRM=yes bash scripts/restore.sh "$ARCHIVE"
EOF
  exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "==> extracting the backup"
tar -C "$TMP" -xzf "$ARCHIVE"
[[ -f "$TMP/jobs.sqlite3" ]] || die "archive has no jobs.sqlite3"

if command -v sqlite3 >/dev/null; then
  RESULT="$(sqlite3 "$TMP/jobs.sqlite3" 'PRAGMA integrity_check;' 2>&1 || true)"
  [[ "$RESULT" == "ok" ]] || die "backup is corrupt (integrity_check: $RESULT)"
  echo "==> backup integrity_check: ok"
fi

echo "==> stopping api and worker (all SQLite writers)"
docker compose stop worker >/dev/null 2>&1 || true
docker compose stop api    >/dev/null 2>&1 || true

STAMP="$(date +%Y%m%d-%H%M%S)"
ASIDE="/data/.pre-restore-${STAMP}"

# Git Bash on Windows rewrites /data/... into a host path before docker sees it;
# MSYS_NO_PATHCONV=1 disables that. On a Linux host the variable is ignored.
msys() { MSYS_NO_PATHCONV=1 "$@"; }

# /data is a volume mount point, so the directory itself cannot be renamed.
# Move its *contents* into a subdirectory of the same volume instead: the
# previous state stays on disk, nothing is deleted, and the rename happens
# within one filesystem. `set -e` is essential — without it a failed `mv` was
# swallowed by the shell and the script reported success while the data had
# never been moved aside.
echo "==> moving current data aside to ${ASIDE}"
msys docker compose run --rm --no-deps --entrypoint sh api -c "
  set -e
  mkdir -p '${ASIDE}'
  for item in /data/* /data/.[!.]*; do
    [ -e \"\$item\" ] || continue
    case \"\$item\" in ${ASIDE}) continue ;; esac
    mv \"\$item\" '${ASIDE}/'
  done
" || die "could not move the current data aside; nothing was replaced"

echo "==> copying the restored database into place"
msys docker compose run --rm --no-deps --entrypoint sh api -c \
  "set -e; cat > /data/jobs.sqlite3" < "$TMP/jobs.sqlite3" \
  || die "could not write the database"

# Verify inside the container, where sqlite3 is guaranteed. A host sqlite3 is
# optional and often absent, and an unverified restore is not a restore.
echo "==> verifying the restored database"
# Compare the last non-empty line: `docker compose run` prints container
# create/progress lines on stdout as well, so a raw equality test against the
# whole capture fails even when sqlite3 returned ok.
RESULT="$(msys docker compose run --rm --no-deps --entrypoint sqlite3 api \
  /data/jobs.sqlite3 'PRAGMA integrity_check;' 2>/dev/null | tr -d '\r' | grep -E '.' | tail -1)"
[[ "$RESULT" == "ok" ]] || die "restored database failed integrity_check: ${RESULT:-no output}"
echo "==> restored database integrity_check: ok"

for dir in assets artifacts; do
  if [[ -d "$TMP/$dir" ]]; then
    echo "==> restoring $dir"
    msys docker compose run --rm --no-deps --entrypoint sh api -c \
      "set -e; mkdir -p /data/$dir && tar -x -C /data/$dir" < <(tar -C "$TMP/$dir" -cf - .) \
      || die "could not restore $dir"
  fi
done

echo "==> starting api + worker"
docker compose up -d api worker

PORT="$(sed -n 's/^STUDIO_PORT=//p' .env | head -1)"; PORT="${PORT:-8080}"
for _ in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
    echo "==> restore complete and the API is healthy"
    echo "    previous data: ${ASIDE} (kept, not deleted)"
    exit 0
  fi
  sleep 3
done

die "API did not come back after the restore; previous data is at ${ASIDE}"
