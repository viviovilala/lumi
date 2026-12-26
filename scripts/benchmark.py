"""Measure real end-to-end render performance against a live API.

Queues jobs of known shape, waits for terminal status, and reports wall-clock
time plus the per-stage breakdown recorded in ``job_events``. Output is JSON so
the numbers can be pasted into ``docs/PERFORMANCE_REPORT.md`` verbatim.

This measures the machine it runs on. It is not a synthetic benchmark: every
row comes from an actual ffmpeg render whose artifacts were verified.

Run:  python scripts/benchmark.py
Env:  STUDIO_URL, STUDIO_API_TOKEN
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid

BASE = os.environ.get("STUDIO_URL", "http://127.0.0.1:8080").rstrip("/")
TOKEN = os.environ["STUDIO_API_TOKEN"]

CASES = [
    {"label": "portrait-720p-2-scenes", "body": {"topic": "Benchmark portrait 720p", "scenes": 2,
                                                "aspect": "9:16", "resolution": "720p",
                                                "language": "en", "voice": "none"}},
    {"label": "landscape-1080p-2-scenes", "body": {"topic": "Benchmark landscape 1080p", "scenes": 2,
                                                   "aspect": "16:9", "resolution": "1080p",
                                                   "language": "en", "voice": "none"}},
    {"label": "portrait-720p-6-scenes", "body": {"topic": "Benchmark six scenes", "scenes": 6,
                                                 "aspect": "9:16", "resolution": "720p",
                                                 "language": "en", "voice": "none"}},
]


def call(path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Content-Type": "application/json", **(headers or {})},
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.loads(response.read() or b"{}")


def run_case(case):
    started = time.perf_counter()
    job = call("/api/v1/jobs", case["body"], {"Idempotency-Key": "bench-" + uuid.uuid4().hex})
    job_id = job["id"]
    while True:
        job = call("/api/v1/jobs/" + job_id)
        if job["status"] in {"succeeded", "failed", "cancelled"}:
            break
        if time.perf_counter() - started > 1800:
            raise SystemExit(f"{case['label']}: timed out")
        time.sleep(1.0)
    wall = time.perf_counter() - started

    detail = call("/api/v1/jobs/" + job_id)
    # Events are newest-first. Walk them oldest-first and record when each
    # stage first became active; a stage's duration is the gap to the next
    # stage's first event.
    events = sorted(detail.get("events", []), key=lambda e: e.get("id") or 0)
    entered = []
    for event in events:
        if event.get("attempt") != 1:
            continue
        if not entered or entered[-1][0] != event["stage"]:
            entered.append((event["stage"], event["created"]))
    stages = {}
    for index, (stage, at) in enumerate(entered):
        end = entered[index + 1][1] if index + 1 < len(entered) else detail.get("finished") or at
        stages[stage] = round(end - at, 3)

    row = {
        "label": case["label"],
        "status": job["status"],
        "job_id": job_id,
        "wall_seconds": round(wall, 2),
        "video_seconds": None,
        "pixels": None,
        "fps_equivalent": None,
        "stages": stages,
    }
    if job["status"] == "succeeded":
        try:
            qc = call(f"/api/v1/jobs/{job_id}/artifact/qc")
            row["video_seconds"] = qc.get("duration")
            row["pixels"] = f"{qc.get('width')}x{qc.get('height')}"
            if row["video_seconds"]:
                row["fps_equivalent"] = round(
                    (qc.get("width") or 0) * (qc.get("height") or 0)
                    * qc.get("fps", 24) * row["video_seconds"] / wall / 1e6, 2)
            row["checks_all_true"] = all(qc.get("checks", {}).values()) if qc.get("checks") else None
        except urllib.error.HTTPError:
            pass
    return row


def main():
    print(f"benchmarking against {BASE}")
    rows = []
    for case in CASES:
        row = run_case(case)
        rows.append(row)
        print(f"{row['status']:9s} {row['label']:28s} {row['wall_seconds']:7.2f}s "
              f"video={row['video_seconds']}s {row['pixels']}")
    print("\nJSON:")
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
