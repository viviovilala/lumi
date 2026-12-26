# Rollback

How to get back to a known-good state. Three levels, from lightest to heaviest.

> These commands were validated against the release artifacts (both compose
> files parse, the image builds, the stack runs). They were not executed on the
> operator's LXC, because deployment was not authorised. Rehearse them on a
> scratch host before relying on them in an incident.

Most of this is scripted, so you do not have to retype it under pressure:

| Situation | Script |
|---|---|
| Routine backup | `bash scripts/backup.sh [dest]` |
| Restore a backup | `HAU_RESTORE_CONFIRM=yes bash scripts/restore.sh <backup.tar.gz>` |
| Apply a new release | `bash scripts/update.sh <release.zip>` |
| Go back to the previous release | `bash scripts/rollback.sh <previous-tree>` |

`restore.sh` moves the current `/data` aside as `/data.pre-restore-<stamp>`
rather than deleting it, and `update.sh` keeps the replaced tree as
`<root>.previous-<stamp>`. Neither deletes a volume. The manual procedures below
remain the reference for what those scripts do.

---

## 0. Know your starting point

Before any change, record what is running:

```bash
cd hau-ai-video-studio
docker compose images
docker compose ps
grep '^STUDIO_API_TOKEN=' .env | cut -c1-24    # first 24 chars only, to identify it
```

The image tag is `hau-video-studio:1.0-rc2`. Note it — rollback usually means
returning to a previously tagged image.

---

## 1. Level 1 — restart, no data loss

Use when a service is unhealthy but the data is fine (a stuck worker, a bad
config edit, a transient provider error).

```bash
# restart everything
docker compose restart api worker

# or recreate without rebuilding (picks up .env changes)
docker compose up -d --force-recreate api worker
```

Check:

```bash
docker compose ps
docker compose logs --tail=30 api
```

If `.env` was the problem, restore it first. Keep a copy before editing:

```bash
cp .env .env.bak
```

---

## 2. Level 2 — return to a previous release

Use when a new version misbehaves and you need the old code back. The database
is **not** rolled back by this; the schema only ever adds columns, so an older
build reads a newer database safely (it ignores the columns it does not know).

### If you kept the previous image

```bash
docker compose down
docker tag hau-video-studio:1.0.0-rc0 hau-video-studio:1.0.0-rc1   # restore the old tag
docker compose up -d api worker
```

### If you must rebuild from the old source

```bash
docker compose down
git stash                     # keep local edits
git checkout <previous-tag-or-commit>    # or unpack the previous ZIP
docker compose up -d --build api worker
```

Confirm:

```bash
docker compose ps
bash scripts/smoke.sh
```

`schema_version` in the `meta` table may be higher than the old code expects.
That is fine — the old code does not read it and does not drop columns.

---

## 3. Level 3 — restore the database

Use when the database is corrupt, or data must be returned to an earlier point.
This **does** lose anything written after the backup.

### Stop the worker first

Never restore under a running worker; it holds a lease and would write over the
restored file.

```bash
docker compose stop worker
```

### Restore

```bash
# copy the backup into the data volume
docker compose cp /var/backups/hau-studio/jobs-2026-12-26.sqlite3 api:/data/jobs.sqlite3

# remove stale WAL/SHM sidecars, or SQLite may replay them onto the restored file
docker compose exec -T api sh -c 'rm -f /data/jobs.sqlite3-wal /data/jobs.sqlite3-shm'

docker compose start worker
```

Verify:

```bash
TOKEN=$(grep '^STUDIO_API_TOKEN=' .env | cut -d= -f2-)
curl -s -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8080/api/v1/jobs?limit=3 | python3 -m json.tool
```

The jobs you expect should be present, and `worker.healthy` should become `true`
within one heartbeat (`WORKER_HEARTBEAT_SECONDS`, default 10 s).

### Restore artifacts and assets too

If you also back up `data/artifacts/` and `data/assets/`:

```bash
docker compose stop worker
tar -xzf /var/backups/hau-studio/artifacts-2026-12-26.tar.gz -C data/
tar -xzf /var/backups/hau-studio/assets-2026-12-26.tar.gz -C data/
docker compose start worker
```

The database references these by UUID; a mismatch shows as `404` on an artifact
route rather than a crash.

---

## 4. Full teardown

Only when decommissioning. **This deletes all rendered output, uploads and the
database.**

```bash
docker compose down                       # stop and remove containers
docker compose down -v                    # also remove named volumes
rm -rf data/                              # remove bind-mounted data
```

Before doing this, confirm the backup exists and is readable:

```bash
ls -lh /var/backups/hau-studio/
sqlite3 /var/backups/hau-studio/jobs-2026-12-26.sqlite3 'select count(*) from jobs;'
```

If that query does not return a number, the backup is not usable — do not delete
`data/`.

The image can be removed separately:

```bash
docker rmi hau-video-studio:1.0.0-rc1
```

---

## 5. Decision guide

| Situation | Level | Data risk |
|---|---|---|
| Worker stuck, API unhealthy | 1 | None |
| Bad `.env` edit | 1 | None |
| New release breaks behaviour | 2 | None |
| Database corrupted | 3 | Loses writes since backup |
| Wrong data written, need earlier state | 3 | Loses writes since backup |
| Decommissioning | Teardown | Everything |

---

## 6. Before you roll back — capture evidence

A rollback destroys the state that explains the failure. Save it first:

```bash
mkdir -p /tmp/hau-incident-$(date +%F)
docker compose logs --no-color > /tmp/hau-incident-$(date +%F)/compose.log 2>&1
TOKEN=$(grep '^STUDIO_API_TOKEN=' .env | cut -d= -f2-)
curl -s -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8080/api/v1/system/health \
  > /tmp/hau-incident-$(date +%F)/health.json
docker compose exec -T api \
  sqlite3 /data/jobs.sqlite3 "select id,status,error_code,attempt from jobs where status='failed';" \
  > /tmp/hau-incident-$(date +%F)/failed-jobs.txt
```

The logs contain no secrets: the API never logs the token or the provider key,
and provider error bodies are replaced with typed codes.
