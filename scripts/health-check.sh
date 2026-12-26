#!/usr/bin/env bash
# Assert that the running stack is actually healthy.
#
# This checks behaviour, not container state: the API must answer /health, the
# authenticated health endpoint must report a live worker and a working render
# toolchain. A container can be "Up" while the worker is dead or ffmpeg is
# missing, which would silently fail every job.
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "health-check: $*" >&2; exit 1; }

[[ -f .env ]] || die "missing .env"
TOKEN="$(sed -n 's/^STUDIO_API_TOKEN=//p' .env | head -1)"
PORT="$(sed -n 's/^STUDIO_PORT=//p' .env | head -1)"; PORT="${PORT:-8080}"
BASE="http://127.0.0.1:${PORT}"

command -v python3 >/dev/null || die "python3 is required to parse the health payload"

echo "==> liveness: ${BASE}/health"
curl -fsS --max-time 5 "${BASE}/health" >/dev/null || die "API is not answering on ${BASE}"

echo "==> authenticated health: ${BASE}/api/v1/system/health"
PAYLOAD="$(curl -fsS --max-time 10 -H "Authorization: Bearer ${TOKEN}" \
  "${BASE}/api/v1/system/health")" || die "health endpoint refused the request (token?)"

python3 - "$PAYLOAD" <<'PY' || exit 1
import json, sys

data = json.loads(sys.argv[1])
failures = []

worker = data.get("worker") or {}
if not worker.get("healthy"):
    failures.append(
        f"no live worker (count={worker.get('count')}, alive={worker.get('alive')})"
    )

render = data.get("render") or {}
for tool in ("ffmpeg", "ffprobe"):
    if not render.get(tool):
        failures.append(f"{tool} is not available inside the container")

storage = data.get("storage") or {}
limit_mb = storage.get("limit_mb") or 0
used_mb = (storage.get("used_bytes") or 0) / (1024 * 1024)
if limit_mb and used_mb > limit_mb * 0.9:
    failures.append(f"storage at {used_mb:.0f} MB of {limit_mb} MB")

queue = (data.get("queue") or {}).get("counts") or {}
stuck = queue.get("running") or 0

api = data.get("api") or {}
print(f"    api     : v{api.get('version')} ({api.get('platform')})")
print(f"    worker  : {worker.get('alive')} alive of {worker.get('count')}")
print(f"    render  : ffmpeg={render.get('ffmpeg')} ffprobe={render.get('ffprobe')} "
      f"fps={render.get('fps')} threads={render.get('threads')}")
print(f"    storage : {used_mb:.1f} MB of {limit_mb} MB")
print(f"    queue   : {queue}")

if stuck:
    print(f"    note    : {stuck} job(s) currently running")

if failures:
    print("\nhealth-check: FAIL", file=sys.stderr)
    for item in failures:
        print(f"  - {item}", file=sys.stderr)
    sys.exit(1)

print("\nhealth-check: PASS")
PY

echo
echo "==> containers"
docker compose ps
