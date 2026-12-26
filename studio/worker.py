"""Render worker.

One process renders one job at a time. There is no in-process concurrency: the
worker claims a job, runs it to completion, then claims the next. The worker:

* registers itself so ``/api/v1/system/health`` can report liveness,
* renews its lease at every stage boundary,
* converts every failure into a classified ``error_code`` on the job row,
* honours cancellation requests between stages,
* never overwrites a successful attempt.

To increase throughput, run additional worker containers against the same
database. Job claiming is atomic, so workers never collide; size the total CPU
limit to the number of workers rather than running several on a small box.
"""
from __future__ import annotations

import os
import platform
import signal
import socket
import sys
import time
import uuid

from . import config, db
from .errors import CancelledError, LeaseLostError, StudioError, classify
from .pipeline import run as pipeline
from .schema import JobRequest

WORKER_ID = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
_STOP = False


def _install_signals():
    def _stop(signum, frame):
        global _STOP
        _STOP = True

    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, _stop)
            except (ValueError, OSError):
                pass


def work_one() -> bool:
    """Claim and run a single job. Returns False when the queue is empty."""
    job = db.claim(WORKER_ID)
    if not job:
        return False
    ident, attempt = job["id"], job["attempt"]
    db.worker_up(WORKER_ID, socket.gethostname(), os.getpid(), ident, config.API_VERSION)
    progress = pipeline.Progress(ident, attempt)
    started = time.time()
    try:
        JobRequest.model_validate(job["request"])
        manifest = pipeline.execute(job, progress)
        db.update(ident, attempt, "succeeded", 100, "complete")
        db.worker_bump(WORKER_ID, done=True)
        print(
            f"job {ident} attempt {attempt} succeeded in "
            f"{manifest.get('elapsed_seconds', 0)}s",
            flush=True,
        )
    except LeaseLostError:
        print(f"job {ident} lease lost; abandoning attempt {attempt}", flush=True)
    except CancelledError as exc:
        try:
            db.update(ident, attempt, "cancelled", 0, "cancelled", exc.message, "cancelled")
        except LeaseLostError:
            pass
        db.worker_bump(WORKER_ID, failed=True)
        print(f"job {ident} cancelled", flush=True)
    except Exception as exc:  # noqa: BLE001 - every failure must be classified
        code, message, retryable = classify(exc)
        if not isinstance(exc, StudioError):
            message = "Unexpected pipeline error"
        suffix = " (retryable)" if retryable else ""
        print(
            f"job {ident} attempt {attempt} failed: {code}{suffix} "
            f"[{type(exc).__name__}] after {time.time() - started:.1f}s",
            flush=True,
        )
        try:
            db.update(ident, attempt, "failed", 0, "failed", message[:250], code)
        except LeaseLostError:
            pass
        db.worker_bump(WORKER_ID, failed=True)
    finally:
        db.worker_up(WORKER_ID, socket.gethostname(), os.getpid(), None, config.API_VERSION)
    return True


def recover() -> int:
    """Expire leases left behind by dead workers."""
    recovered = 0
    with db.transaction() as conn:
        now = time.time()
        rows = conn.execute(
            "SELECT id, attempt FROM jobs WHERE status='running' AND lease<?", (now,)
        ).fetchall()
        for row in rows:
            conn.execute(
                """UPDATE jobs SET status='failed', stage='interrupted',
                   error='Worker lease expired; retry explicitly',
                   error_code='lease_expired', lease=NULL, updated=?, finished=?
                   WHERE id=? AND attempt=?""",
                (now, now, row["id"], row["attempt"]),
            )
            recovered += 1
    return recovered


def register() -> None:
    """Write this worker's row now, with no job in flight.

    Called once at startup and again on every heartbeat. Kept separate so a
    test can assert the row exists before any job is ever claimed.
    """
    db.worker_up(WORKER_ID, socket.gethostname(), os.getpid(), None, config.API_VERSION)


def main():
    db.init()
    _install_signals()
    print(
        f"worker {WORKER_ID} on {platform.platform()} python {sys.version.split()[0]}",
        flush=True,
    )
    # Register immediately. Without this the row only appears on the first job
    # claim or after 30 idle polls, so a freshly started worker is invisible to
    # /api/v1/system/health for up to a minute and a post-deploy health check
    # fails even though the worker is fine.
    register()
    last_beat = time.time()
    while not _STOP:
        try:
            if work_one():
                last_beat = time.time()
                continue
        except Exception as exc:  # noqa: BLE001 - the loop must survive
            print(f"worker loop error: {type(exc).__name__}", flush=True)
            time.sleep(5)
            continue
        # Beat on the configured interval so liveness never depends on job
        # traffic. Recovering expired leases is cheap, so it rides along.
        if time.time() - last_beat >= config.WORKER_HEARTBEAT_SECONDS:
            last_beat = time.time()
            register()
            recovered = recover()
            if recovered:
                print(f"recovered {recovered} stale job(s)", flush=True)
        time.sleep(config.WORKER_POLL_SECONDS)
    print(f"worker {WORKER_ID} stopped", flush=True)


if __name__ == "__main__":
    main()
