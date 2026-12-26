"""SQLite persistence: jobs, storyboard versions, assets, audit trail, workers.

Concurrency model
-----------------
* WAL journal + ``busy_timeout`` so the API and worker never block on a
  short-lived read.
* Every state transition runs inside ``BEGIN IMMEDIATE`` and is guarded by
  ``(id, attempt)`` so a stale attempt can never clobber a newer one.
* Claiming a job is a single conditional UPDATE: two workers cannot both win.

Schema changes are applied through an additive migration list so an existing
v0.1 database upgrades in place without data loss.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import config

DATA = config.DATA  # kept as a module attribute for test patching

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    request TEXT NOT NULL,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    stage TEXT NOT NULL,
    error TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    lease REAL,
    idem TEXT UNIQUE,
    attempt INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS jobs_status_created ON jobs(status, created);

CREATE TABLE IF NOT EXISTS storyboards (
    id TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    data TEXT NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    approved_at REAL,
    approved_by TEXT,
    job_id TEXT,
    PRIMARY KEY (id, version)
);
CREATE INDEX IF NOT EXISTS storyboards_job ON storyboards(job_id);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    media_type TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    duration REAL,
    license TEXT NOT NULL,
    license_url TEXT,
    provenance TEXT NOT NULL,
    attribution TEXT,
    created REAL NOT NULL,
    job_id TEXT,
    deleted INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS assets_created ON assets(created);

CREATE TABLE IF NOT EXISTS job_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    code TEXT,
    detail TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS job_events_job ON job_events(job_id, created);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT,
    outcome TEXT NOT NULL,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS audit_created ON audit(created);

CREATE TABLE IF NOT EXISTS workers (
    id TEXT PRIMARY KEY,
    host TEXT NOT NULL,
    pid INTEGER NOT NULL,
    started REAL NOT NULL,
    heartbeat REAL NOT NULL,
    current_job TEXT,
    jobs_done INTEGER NOT NULL DEFAULT 0,
    jobs_failed INTEGER NOT NULL DEFAULT 0,
    version TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS provider_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created REAL NOT NULL,
    model TEXT NOT NULL,
    stage TEXT NOT NULL,
    ok INTEGER NOT NULL,
    status INTEGER,
    latency_ms INTEGER,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    total_tokens INTEGER,
    error_code TEXT
);
CREATE INDEX IF NOT EXISTS provider_usage_created ON provider_usage(created);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Additive migrations for databases created by v0.1.
MIGRATIONS = {
    "jobs": [
        ("error_code", "TEXT"),
        ("cancel_requested", "INTEGER NOT NULL DEFAULT 0"),
        ("storyboard_id", "TEXT"),
        ("storyboard_version", "INTEGER"),
        ("started", "REAL"),
        ("finished", "REAL"),
        ("parent_job", "TEXT"),
    ],
}


@contextmanager
def connect():
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATA / "jobs.sqlite3", timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction():
    """Explicit write transaction; rolls back on any exception."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


def _columns(conn, table):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def init():
    with connect() as conn:
        conn.executescript(SCHEMA)
        for table, columns in MIGRATIONS.items():
            existing = _columns(conn, table)
            for name, ddl in columns:
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version','2') "
            "ON CONFLICT(key) DO UPDATE SET value='2'"
        )


# --------------------------------------------------------------------------
# Job helpers
# --------------------------------------------------------------------------
_HIDDEN = {"lease", "idem"}


def decode(row):
    if not row:
        return None
    result = dict(row)
    result["request"] = json.loads(result["request"])
    for key in _HIDDEN:
        result.pop(key, None)
    return result


def get(job_id):
    with connect() as conn:
        return decode(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())


def get_raw(job_id):
    with connect() as conn:
        return conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()


def list_jobs(limit=50, status=None, offset=0):
    query = "SELECT * FROM jobs"
    params: list = []
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        query += " WHERE status IN (" + ",".join("?" * len(statuses)) + ")"
        params.extend(statuses)
    query += " ORDER BY created DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with connect() as conn:
        return [decode(row) for row in conn.execute(query, params)]


def count_jobs():
    with connect() as conn:
        return conn.execute("SELECT count(*) FROM jobs").fetchone()[0]


def active_count(conn):
    return conn.execute(
        "SELECT count(*) FROM jobs WHERE status IN ('queued','running')"
    ).fetchone()[0]


def find_by_idem(idem):
    """Return the job stored under ``idem``, or None. Used to report replays."""
    if not idem:
        return None
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE idem=?", (idem,)).fetchone()
    return decode(row) if row else None


def enqueue(req, idem=None, parent_job=None):
    payload = json.dumps(req, sort_keys=True, ensure_ascii=False)
    now = time.time()
    with transaction() as conn:
        if idem:
            row = conn.execute("SELECT * FROM jobs WHERE idem=?", (idem,)).fetchone()
            if row:
                if row["request"] != payload:
                    from .errors import ConflictError

                    raise ConflictError(
                        "Idempotency key already used with different input"
                    )
                return decode(row)
        if active_count(conn) >= config.MAX_JOBS:
            from .errors import QuotaError

            raise QuotaError("Queue is full")
        job_id = str(uuid.uuid4())
        conn.execute(
            """INSERT INTO jobs
               (id, request, status, progress, stage, error, created, updated,
                lease, idem, attempt, error_code, cancel_requested,
                storyboard_id, storyboard_version, started, finished, parent_job)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id, payload, "queued", 0, "queued", None, now, now,
                None, idem, 0, None, 0,
                req.get("storyboard_id"), req.get("storyboard_version"),
                None, None, parent_job,
            ),
        )
        return decode(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())


def claim(worker_id="local"):
    """Atomically expire stale leases and claim the oldest queued job."""
    now = time.time()
    with transaction() as conn:
        stale = conn.execute(
            """SELECT id, attempt FROM jobs
               WHERE status='running' AND lease IS NOT NULL AND lease<?""",
            (now,),
        ).fetchall()
        for row in stale:
            conn.execute(
                """UPDATE jobs SET status='failed', stage='interrupted',
                   error='Worker lease expired; retry explicitly',
                   error_code='lease_expired', updated=?, lease=NULL, finished=?
                   WHERE id=? AND attempt=? AND status='running'""",
                (now, now, row["id"], row["attempt"]),
            )
            _event(conn, row["id"], row["attempt"], "interrupted", "failed",
                   "lease_expired", "lease expired")
        row = conn.execute(
            "SELECT id FROM jobs WHERE status='queued' ORDER BY created LIMIT 1"
        ).fetchone()
        if not row:
            return None
        conn.execute(
            """UPDATE jobs SET status='running', stage='planning', progress=5,
               attempt=attempt+1, updated=?, lease=?, started=COALESCE(started,?)
               WHERE id=? AND status='queued'""",
            (now, now + config.LEASE_SECONDS, now, row["id"]),
        )
        return decode(conn.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone())


def update(job_id, attempt, status, progress, stage, error=None, error_code=None):
    """Guarded transition. Raises LeaseLostError if a newer attempt owns the job."""
    from .errors import LeaseLostError

    now = time.time()
    finished = now if status in {"succeeded", "failed", "cancelled"} else None
    with transaction() as conn:
        cur = conn.execute(
            """UPDATE jobs SET status=?, progress=?, stage=?, error=?, error_code=?,
               updated=?, lease=?, finished=COALESCE(jobs.finished,?)
               WHERE id=? AND attempt=? AND status='running'""",
            (
                status, progress, stage, error, error_code, now,
                now + config.LEASE_SECONDS if status == "running" else None,
                finished, job_id, attempt,
            ),
        )
        if cur.rowcount != 1:
            raise LeaseLostError("Job lease lost")
        _event(conn, job_id, attempt, stage, status, error_code, error)


def heartbeat(job_id, attempt):
    """Refresh the lease. Returns False if the lease was lost."""
    now = time.time()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE jobs SET lease=?, updated=? WHERE id=? AND attempt=? AND status='running'",
            (now + config.LEASE_SECONDS, now, job_id, attempt),
        )
        return cur.rowcount == 1


def request_cancel(job_id):
    now = time.time()
    with transaction() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        if row["status"] in {"succeeded", "failed", "cancelled"}:
            from .errors import ConflictError

            raise ConflictError(f"Job already {row['status']}")
        if row["status"] == "queued":
            conn.execute(
                """UPDATE jobs SET status='cancelled', stage='cancelled',
                   progress=0, updated=?, finished=? WHERE id=?""",
                (now, now, job_id),
            )
        else:
            conn.execute(
                "UPDATE jobs SET cancel_requested=1, updated=? WHERE id=?", (now, job_id)
            )
        _event(conn, job_id, row["attempt"], "cancel", "cancelled", None, None)
        return decode(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())


def cancel_requested(job_id, attempt):
    with connect() as conn:
        row = conn.execute(
            "SELECT cancel_requested FROM jobs WHERE id=? AND attempt=?",
            (job_id, attempt),
        ).fetchone()
        return bool(row and row["cancel_requested"])


def retry(job_id, parent=True):
    now = time.time()
    with transaction() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        if row["status"] not in {"failed", "cancelled"}:
            from .errors import ConflictError

            raise ConflictError("Only failed or cancelled jobs can be retried")
        if active_count(conn) >= config.MAX_JOBS:
            from .errors import QuotaError

            raise QuotaError("Queue is full")
        conn.execute(
            """UPDATE jobs SET status='queued', stage='queued', progress=0,
               error=NULL, error_code=NULL, cancel_requested=0, updated=?,
               lease=NULL, finished=NULL WHERE id=?""",
            (now, job_id),
        )
        _event(conn, job_id, row["attempt"], "retry", "queued", None, None)
        return decode(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())


def queue_stats():
    with connect() as conn:
        rows = conn.execute("SELECT status, count(*) c FROM jobs GROUP BY status").fetchall()
        return {row["status"]: row["c"] for row in rows}


def job_dir(job_id, attempt):
    return DATA / "artifacts" / str(uuid.UUID(job_id)) / f"attempt-{int(attempt)}"


# --------------------------------------------------------------------------
# Events / audit
# --------------------------------------------------------------------------
def _event(conn, job_id, attempt, stage, status, code, detail):
    conn.execute(
        """INSERT INTO job_events(job_id, attempt, stage, status, code, detail, created)
           VALUES (?,?,?,?,?,?,?)""",
        (job_id, attempt, stage, status, code, (detail or "")[:400], time.time()),
    )


def events(job_id, limit=100):
    with connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM job_events WHERE job_id=? ORDER BY id DESC LIMIT ?",
                (job_id, limit),
            )
        ]


def audit(actor, action, target=None, outcome="ok", detail=None):
    if not config.AUDIT_LOG:
        return
    try:
        with connect() as conn:
            conn.execute(
                """INSERT INTO audit(created, actor, action, target, outcome, detail)
                   VALUES (?,?,?,?,?,?)""",
                (time.time(), actor[:80], action[:80], (target or "")[:80],
                 outcome[:40], (detail or "")[:300]),
            )
    except sqlite3.Error:
        pass


def recent_audit(limit=50):
    with connect() as conn:
        return [
            dict(row)
            for row in conn.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        ]


# --------------------------------------------------------------------------
# Storyboards
# --------------------------------------------------------------------------
def save_storyboard(storyboard_id, data, *, status="draft", job_id=None, version=None):
    now = time.time()
    with transaction() as conn:
        if version is None:
            row = conn.execute(
                "SELECT MAX(version) v FROM storyboards WHERE id=?", (storyboard_id,)
            ).fetchone()
            version = (row["v"] or 0) + 1
        conn.execute(
            """INSERT INTO storyboards(id, version, status, data, created, updated,
               approved_at, approved_by, job_id)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id, version) DO UPDATE SET
                 data=excluded.data, updated=excluded.updated, status=excluded.status""",
            (storyboard_id, version, status, json.dumps(data, ensure_ascii=False),
             now, now, None, None, job_id),
        )
        return version


def get_storyboard(storyboard_id, version=None):
    with connect() as conn:
        if version is None:
            row = conn.execute(
                "SELECT * FROM storyboards WHERE id=? ORDER BY version DESC LIMIT 1",
                (storyboard_id,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM storyboards WHERE id=? AND version=?",
                (storyboard_id, version),
            ).fetchone()
        return _decode_storyboard(row)


def _decode_storyboard(row):
    if not row:
        return None
    data = dict(row)
    data["storyboard"] = json.loads(data.pop("data"))
    return data


def list_storyboards(limit=50, status=None):
    with connect() as conn:
        query = """
            SELECT s.* FROM storyboards s
            JOIN (SELECT id, MAX(version) v FROM storyboards GROUP BY id) m
              ON m.id = s.id AND m.v = s.version
        """
        params: list = []
        if status:
            query += " WHERE s.status=?"
            params.append(status)
        query += " ORDER BY s.updated DESC LIMIT ?"
        params.append(limit)
        return [_decode_storyboard(row) for row in conn.execute(query, params)]


def approve_storyboard(storyboard_id, version, approved_by="operator"):
    now = time.time()
    with transaction() as conn:
        row = conn.execute(
            "SELECT * FROM storyboards WHERE id=? AND version=?",
            (storyboard_id, version),
        ).fetchone()
        if not row:
            from .errors import NotFoundError

            raise NotFoundError("Storyboard version not found")
        conn.execute(
            "UPDATE storyboards SET status='superseded', updated=? WHERE id=? AND status='approved'",
            (now, storyboard_id),
        )
        conn.execute(
            """UPDATE storyboards SET status='approved', approved_at=?, approved_by=?,
               updated=? WHERE id=? AND version=?""",
            (now, approved_by[:80], now, storyboard_id, version),
        )
        return _decode_storyboard(
            conn.execute(
                "SELECT * FROM storyboards WHERE id=? AND version=?",
                (storyboard_id, version),
            ).fetchone()
        )


def approved_storyboard(storyboard_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM storyboards WHERE id=? AND status='approved' "
            "ORDER BY version DESC LIMIT 1",
            (storyboard_id,),
        ).fetchone()
        return _decode_storyboard(row)


# --------------------------------------------------------------------------
# Assets
# --------------------------------------------------------------------------
def add_asset(record):
    with transaction() as conn:
        conn.execute(
            """INSERT INTO assets(id, filename, stored_name, kind, media_type, bytes,
               sha256, width, height, duration, license, license_url, provenance,
               attribution, created, job_id, deleted)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)""",
            (
                record["id"], record["filename"], record["stored_name"], record["kind"],
                record["media_type"], record["bytes"], record["sha256"],
                record.get("width"), record.get("height"), record.get("duration"),
                record["license"], record.get("license_url", ""), record["provenance"],
                record.get("attribution", ""), time.time(), record.get("job_id"),
            ),
        )
        return get_asset(record["id"], conn=conn)


def get_asset(asset_id, conn=None):
    if conn is None:
        with connect() as c:
            return get_asset(asset_id, conn=c)
    row = conn.execute("SELECT * FROM assets WHERE id=? AND deleted=0", (asset_id,)).fetchone()
    return dict(row) if row else None


def list_assets(limit=200, kind=None):
    with connect() as conn:
        query = "SELECT * FROM assets WHERE deleted=0"
        params: list = []
        if kind:
            query += " AND kind=?"
            params.append(kind)
        query += " ORDER BY created DESC LIMIT ?"
        params.append(limit)
        return [dict(row) for row in conn.execute(query, params)]


def delete_asset(asset_id):
    with transaction() as conn:
        cur = conn.execute("UPDATE assets SET deleted=1 WHERE id=?", (asset_id,))
        return cur.rowcount == 1


def asset_bytes_total():
    with connect() as conn:
        row = conn.execute("SELECT COALESCE(SUM(bytes),0) s FROM assets WHERE deleted=0").fetchone()
        return int(row["s"])


# --------------------------------------------------------------------------
# Workers
# --------------------------------------------------------------------------
def worker_up(worker_id, host, pid, current_job=None, version=""):
    now = time.time()
    stale_cutoff = now - config.WORKER_STALE_SECONDS
    with connect() as conn:
        # Drop rows from processes that stopped heartbeating. Without this a
        # recreated container leaves a dead row behind and /system/health
        # reports a worker count that never shrinks.
        conn.execute("DELETE FROM workers WHERE heartbeat < ?", (stale_cutoff,))
        conn.execute(
            """INSERT INTO workers(id, host, pid, started, heartbeat, current_job, version)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat,
                 current_job=excluded.current_job, version=excluded.version""",
            (worker_id, host, pid, now, now, current_job, version),
        )


def worker_bump(worker_id, *, done=False, failed=False):
    column = "jobs_done" if done else "jobs_failed"
    with connect() as conn:
        conn.execute(f"UPDATE workers SET {column}={column}+1 WHERE id=?", (worker_id,))


def workers():
    cutoff = time.time() - config.WORKER_STALE_SECONDS
    with connect() as conn:
        return [
            {**dict(row), "alive": row["heartbeat"] >= cutoff}
            for row in conn.execute("SELECT * FROM workers ORDER BY heartbeat DESC")
        ]


# --------------------------------------------------------------------------
# Provider usage telemetry
# --------------------------------------------------------------------------
def record_usage(model, stage, ok, status=None, latency_ms=None, usage=None, error_code=None):
    usage = usage or {}
    try:
        with connect() as conn:
            conn.execute(
                """INSERT INTO provider_usage(created, model, stage, ok, status,
                   latency_ms, prompt_tokens, completion_tokens, total_tokens, error_code)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    time.time(), model[:120], stage[:40], 1 if ok else 0, status,
                    latency_ms, usage.get("prompt_tokens"), usage.get("completion_tokens"),
                    usage.get("total_tokens"), error_code,
                ),
            )
    except sqlite3.Error:
        pass


def provider_calls_today():
    import datetime as _dt

    start = _dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    with connect() as conn:
        row = conn.execute(
            "SELECT count(*) c FROM provider_usage WHERE created>=?", (start,)
        ).fetchone()
        return int(row["c"])


def usage_summary(limit=500):
    with connect() as conn:
        rows = conn.execute(
            """SELECT model, stage, ok, status, latency_ms, total_tokens, error_code, created
               FROM provider_usage ORDER BY id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]


# --------------------------------------------------------------------------
# Retention / maintenance
# --------------------------------------------------------------------------
def purge_old(days, dry_run=True):
    cutoff = time.time() - days * 86400
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, attempt FROM jobs WHERE status IN ('succeeded','failed','cancelled') "
            "AND updated<?",
            (cutoff,),
        ).fetchall()
    removed = 0
    freed = 0
    for row in rows:
        folder = job_dir(row["id"], row["attempt"])
        if not folder.is_dir():
            continue
        size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
        if dry_run:
            removed += 1
            freed += size
            continue
        import shutil

        shutil.rmtree(folder, ignore_errors=True)
        removed += 1
        freed += size
    return {"candidates": len(rows), "removed": removed, "bytes_freed": freed, "dry_run": dry_run}


def disk_usage():
    root = DATA
    total = 0
    count = 0
    if root.is_dir():
        for path in root.rglob("*"):
            try:
                if path.is_file():
                    total += path.stat().st_size
                    count += 1
            except OSError:
                continue
    return {"bytes": total, "files": count, "limit_mb": config.STORAGE_LIMIT_MB}
