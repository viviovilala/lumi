# Database Schema

One SQLite database per studio instance:

```
$STUDIO_DATA/jobs.sqlite3
```

WAL mode, synchronous=NORMAL, foreign_keys=ON, `busy_timeout=30000`. The API
process and every worker process share this single file. WAL lets readers
proceed while the worker writes, and the 30-second busy timeout plus a single
short transaction per claim means neither process blocks under normal load.

Connection pragmas (set in `studio/db.py` on every connect):

```sql
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=30000;
```

---

## 1. Tables

### `jobs`

The queue and the system of record for every render request.

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | UUID v4 |
| `request` | TEXT NOT NULL | Normalised `JobRequest` as JSON (sorted keys) |
| `status` | TEXT NOT NULL | `queued` / `running` / `succeeded` / `failed` / `cancelled` |
| `progress` | INTEGER NOT NULL DEFAULT 0 | 0–100, monotonic within an attempt |
| `stage` | TEXT NOT NULL | Current stage key |
| `error` | TEXT | Human-readable failure message |
| `error_code` | TEXT | Machine-readable code (migration) |
| `created` | REAL NOT NULL | Unix seconds |
| `updated` | REAL NOT NULL | Unix seconds |
| `lease` | REAL | Current claim expiry (Unix seconds) |
| `idem` | TEXT UNIQUE | Idempotency key; NULL when not supplied |
| `attempt` | INTEGER NOT NULL DEFAULT 0 | Incremented atomically on each claim |
| `cancel_requested` | INTEGER NOT NULL DEFAULT 0 | Set by cancel; checked at stage boundaries |
| `storyboard_id` | TEXT | Bound storyboard, if any |
| `storyboard_version` | INTEGER | Bound version |
| `started` | REAL | First claim time |
| `finished` | REAL | Terminal time |
| `parent_job` | TEXT | Set when the job was produced by a retry (audit link) |

Index: `jobs_status_created (status, created)` — serves both the claim
`ORDER BY created` and the status filter on the list endpoint.

### `storyboards`

Versioned, immutable storyboards. Editing never updates a row; it inserts a new
`(id, version)`.

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT NOT NULL | Storyboard UUID |
| `version` | INTEGER NOT NULL | Starts at 1, increments per edit |
| `status` | TEXT NOT NULL DEFAULT 'draft' | `draft` / `approved` |
| `data` | TEXT NOT NULL | Full `Storyboard` JSON |
| `created` | REAL NOT NULL | |
| `updated` | REAL NOT NULL | |
| `approved_at` | REAL | |
| `approved_by` | TEXT | Operator label or `studio-ui` / `mcp` |
| `job_id` | TEXT | Set when the storyboard was created for a job |

Primary key: `(id, version)`. Index: `storyboards_job (job_id)`.

### `assets`

Uploaded or imported media with licence and provenance.

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | UUID; stored filename is also this id |
| `filename` | TEXT NOT NULL | Sanitised display name only |
| `stored_name` | TEXT NOT NULL | UUID-based on-disk name |
| `kind` | TEXT NOT NULL | `image` / `video` / `audio` |
| `media_type` | TEXT NOT NULL | Sniffed MIME type |
| `bytes` | INTEGER NOT NULL | Size on disk |
| `sha256` | TEXT NOT NULL | Content hash for provenance |
| `width` / `height` | INTEGER | For visual assets |
| `duration` | REAL | For video/audio |
| `license` | TEXT NOT NULL | Rights declaration (required at upload) |
| `license_url` | TEXT | |
| `provenance` | TEXT NOT NULL | `upload` or `remote-import` plus detail |
| `attribution` | TEXT | |
| `created` | REAL NOT NULL | |
| `job_id` | TEXT | Job this asset was uploaded for, if any |
| `deleted` | INTEGER NOT NULL DEFAULT 0 | Soft delete |

Index: `assets_created (created)`.

### `job_events`

Append-only event trail, keyed by attempt.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `job_id` | TEXT NOT NULL | |
| `attempt` | INTEGER NOT NULL | Which attempt produced the event |
| `stage` | TEXT NOT NULL | |
| `status` | TEXT NOT NULL | `started` / `ok` / `failed` / `retry` / `skipped` |
| `code` | TEXT | Error code when failed |
| `detail` | TEXT | Short message |
| `created` | REAL NOT NULL | |

Index: `job_events_job (job_id, created)`.

### `audit`

Operator-action audit trail, separate from pipeline events.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `created` | REAL NOT NULL | |
| `actor` | TEXT NOT NULL | `operator` / `reader` / `system` |
| `action` | TEXT NOT NULL | e.g. `job.create`, `system.purge` |
| `target` | TEXT | Job/asset/storyboard id |
| `outcome` | TEXT NOT NULL | `ok` / `denied` / `error` |
| `detail` | TEXT | Short JSON or text |

Index: `audit_created (created)`.

### `workers`

Live worker registry, refreshed by heartbeat.

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | `<host>-<pid>-<rand>` |
| `host` | TEXT NOT NULL | Hostname |
| `pid` | INTEGER NOT NULL | Process id |
| `started` | REAL NOT NULL | |
| `heartbeat` | REAL NOT NULL | Last heartbeat; freshness is `now - heartbeat < WORKER_STALE_SECONDS` |
| `current_job` | TEXT | Job being executed |
| `jobs_done` | INTEGER NOT NULL DEFAULT 0 | |
| `jobs_failed` | INTEGER NOT NULL DEFAULT 0 | |
| `version` | TEXT NOT NULL DEFAULT '' | Worker software version |

`worker.alive` in `/system/health` is `COUNT(*)` of rows with a fresh heartbeat.
`worker.healthy` is `alive > 0`.

### `provider_usage`

One row per paid provider call. Used for the daily budget and the Providers
screen.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `created` | REAL NOT NULL | |
| `model` | TEXT NOT NULL | |
| `stage` | TEXT NOT NULL | `storyboard` / `regenerate` / `probe` |
| `ok` | INTEGER NOT NULL | 0/1 |
| `status` | INTEGER | HTTP status |
| `latency_ms` | INTEGER | |
| `prompt_tokens` / `completion_tokens` / `total_tokens` | INTEGER | When the provider reports them |
| `error_code` | TEXT | |

Index: `provider_usage_created (created)`.

### `meta`

Small key/value store for migration markers and counters.

| Column | Type | Notes |
|---|---|---|
| `key` | TEXT PK | |
| `value` | TEXT NOT NULL | |

Used for the schema version marker (e.g. `schema_version`).

---

## 2. Entity relationships

```
jobs.request ──references──▶ assets.id        (asset_ids, validated at enqueue)
jobs.storyboard_id ───────▶ storyboards.id     (no FK; validated in the API)
jobs.id ────────1:N──────▶ job_events.job_id
jobs.id ────────1:N──────▶ storyboards.job_id
jobs.id ────────0:N──────▶ assets.job_id
workers.current_job ──────▶ jobs.id
```

`jobs.idem` is the only uniqueness constraint that carries business meaning:
the database, not the application, decides whether an enqueue is a duplicate.

---

## 3. Migrations

Migrations are additive and run on startup through `db.init()`. The current
`MIGRATIONS` map has one entry:

```python
MIGRATIONS = {
    "jobs": [
        ("error_code", "TEXT"),
        ("cancel_requested", "INTEGER NOT NULL DEFAULT 0"),
        ("storyboard_id", "TEXT"),
        ("storyboard_version", "INTEGER"),
        ("started", "REAL"),
        ("finished", "REAL"),
        ("parent_job", "TEXT"),
    ]
}
```

For each `(column, ddl)` in the list, `init()` reads
`PRAGMA table_info(jobs)` and runs `ALTER TABLE jobs ADD COLUMN <column> <ddl>`
only when the column is missing. A v0.1 database therefore upgrades in place,
keeping every existing row, with no manual SQL and no data copy.

To add a migration: append a `(column, ddl)` pair to the relevant table's list.
Never drop or rename a column in a migration — the additive rule is what makes
in-place upgrades safe.

---

## 4. Backup and restore

Backup while the studio is idle (or accept a consistent snapshot with the
SQLite online backup API):

```bash
sqlite3 data/jobs.sqlite3 ".backup '/backup/jobs-$(date +%F).sqlite3'"
```

Restore:

```bash
docker compose stop worker
cp /backup/jobs-2026-12-26.sqlite3 data/jobs.sqlite3
docker compose start worker
```

Also back up `data/artifacts/` and `data/assets/` if you need to keep rendered
output and uploads; the database references them by id but does not embed them.

Retention: `JOB_RETENTION_DAYS` (default 90) and `ASSET_RETENTION_DAYS`
(default 90) bound what `POST /api/v1/system/purge` removes.

---

## 5. Storage growth and purge

- Every attempt writes its own directory under `data/artifacts/<job>/attempt-<n>/`.
- A retried job keeps the failed attempt's artifacts for diagnosis until purge.
- `POST /api/v1/system/purge?days=90&dry_run=true` previews removals.
- `POST /api/v1/system/purge?days=90&dry_run=false` removes them and writes an
  `audit` row with the result.
- `STORAGE_LIMIT_MB` (default 4096) is checked before enqueue; jobs are refused
  with `quota_exceeded` when exceeded so the disk cannot fill silently.

---

## 6. Concurrency invariants

1. **Claim exclusivity.** `claim()` runs `UPDATE ... WHERE id = (SELECT ...)`
   inside `BEGIN IMMEDIATE`, returning the row id and attempt. Two workers
   cannot claim the same job.
2. **Lease recovery.** A running job whose `lease` is in the past is marked
   `failed` with `error_code='lease_expired'` and can be retried. The worker
   holding a lost lease gets `lease_lost` when it next heartbeats.
3. **Attempt isolation.** Artifacts go to `attempt-<n>` derived from the
   claimed `attempt` value, so a retry can never overwrite a previous attempt.
4. **Idempotent enqueue.** `UNIQUE(idem)` plus a pre-check in one transaction.
   A duplicate with an identical body returns the original row; a duplicate
   with a different body raises `conflict`.
5. **Event ordering.** `job_events` is append-only with an autoincrement id, so
   the trail for a job is a stable chronological sequence.
