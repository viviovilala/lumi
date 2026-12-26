# External LXC Deployment — Hau AI Video Studio

**This document is a procedure for you to run. It has not been executed against
any LXC.** Nothing in this project was deployed, and no host was contacted. Gate
**G8** stays **BLOCKED** until you complete steps A–N and the smoke test passes.

**Date:** 26 December 2026 (WIB)

---

## 0. Read this first

| | |
|---|---|
| **Source** | `https://github.com/viviovilala/lumi` |
| **Branch** | `release/lumi-v1.0-rc3` |
| **Commit** | see step D — the branch tip moves as docs are corrected |
| **Files** | 246 |
| **App version** | `1.0.0-rc2` (RC3 changed packaging, scripts and docs only) |
| **Image tag** | `hau-video-studio:1.0-rc2` — pinned in `compose.yaml`, intentionally not `rc3` |
| **Alternative** | `Hau_AI_Video_Studio_v1.0-RC3.zip`, SHA-256 `3c16dea5f97011a8a5bc565899d8c17dd3dcf83e740ec1913baabf676c44c2d4` |

Two ways to get the code: **A6 (git clone, recommended)** or **A6-alt (ZIP)**.
The ZIP is the exact verified artifact. The git branch adds `.gitattributes`
(line-ending pinning), `EXTERNAL_LXC_DEPLOYMENT.md` and a hardened `.gitignore`
(excluding `node_modules/`, `_baseline/`, `*.log`, `logs/`, `.DS_Store`,
`Thumbs.db`, `*.sqlite3*`). Every other file is byte-identical to the ZIP.

**Placeholders:** only `LXC_IP` and `SSH_USER`. Replace them; nothing else is a
placeholder.

**Never run the container privileged.** Every port binds to `127.0.0.1` only,
enforced by `compose.yaml` and re-checked by `deploy.sh`.

---

## A. Resource and OS checks

Do not assume root, a GPU, or unlimited RAM. Run these as your normal user.

```bash
LXC_IP=203.0.113.10          # <- replace
SSH_USER=deploy              # <- replace

ssh "$SSH_USER@$LXC_IP"
```

On the LXC:

```bash
# A1 — OS and architecture
cat /etc/os-release | head -3
uname -m
# expect: Debian 12 (bookworm) or equivalent; x86_64 or aarch64

# A2 — CPU, RAM, disk (minimums: 2 vCPU, 2 GB RAM, 10 GB free)
nproc
free -h
df -h /opt

# A3 — are you root? Not required. Docker group membership is what matters.
id -un
id -nG | tr ' ' '\n' | grep -x docker || echo "NOT in docker group — see A4"

# A4 — only if A3 said NOT in the docker group.
#      Run this yourself; it needs sudo, and the script below does not do it.
sudo usermod -aG docker "$USER"
# then log out and back in, and re-run A3
```

**GPU:** not used and not needed. Rendering is CPU-only ffmpeg (`FFMPEG_THREADS`,
default 2). **RAM:** 2 GB is the floor; each concurrent render worker holds
frames in memory.

**Proxmox containers** need Docker to work inside an LXC:

```
# on the Proxmox host, for THIS container only
pct set <CTID> -features nesting=1
```

---

## B. Docker checks

```bash
# B1 — installed and reachable without sudo
docker --version
docker compose version
docker info >/dev/null && echo "daemon reachable"

# B2 — Compose v2 (the scripts require it)
docker compose version | grep -E 'v2\.|v5\.' && echo "Compose v2+ OK"
```

Required: Docker 24+ with the Compose v2 plugin. If `docker info` fails with a
permissions error, finish A4 first.

The initial pull needs outbound HTTPS to `docker.io` (base image, n8n) and
`docker.n8n.io` (n8n). The build itself needs `deb.debian.org` and `pypi.org`
inside the build context.

---

## C. Get the code (git clone)

```bash
sudo mkdir -p /opt && sudo chown "$USER" /opt
cd /opt

git clone --branch release/lumi-v1.0-rc3 --depth 1 \
  https://github.com/viviovilala/lumi.git hau-ai-video-studio
cd hau-ai-video-studio
```

### C-alt. Get the code (ZIP instead)

```bash
# from your workstation
scp Hau_AI_Video_Studio_v1.0-RC3.zip \
    Hau_AI_Video_Studio_v1.0-RC3.zip.sha256 \
    "$SSH_USER@$LXC_IP:/opt/"

# on the LXC
cd /opt
sha256sum -c Hau_AI_Video_Studio_v1.0-RC3.zip.sha256
# expect: Hau_AI_Video_Studio_v1.0-RC3.zip: OK
unzip Hau_AI_Video_Studio_v1.0-RC3.zip
cd hau-ai-video-studio
```

Do not skip `sha256sum -c`. A mismatch means the file is corrupt or tampered
with; stop.

---

## D. Verify the checkout

The release commit SHA is `60099dd30cb673b8c1a682939a849d4a9ead9e91` (branch
`release/lumi-v1.0-rc3`). Do not trust this document for the SHA — this file is
itself committed, so any doc edit moves the tip. Verify against two things that
cannot drift: the branch name, and the archive checksum the source tree is
pinned to.

```bash
cd /opt/hau-ai-video-studio

# D1 — branch name
git rev-parse --abbrev-ref HEAD
# expect: release/lumi-v1.0-rc3

# D2 — nothing modified locally
git status --porcelain
# expect: (empty)

# D3 — the nine scripts are LF-only (a CRLF .sh breaks on Debian)
git ls-files --eol scripts/*.sh | grep -v 'i/lf' || echo "all scripts LF"
# expect: all scripts LF

# D4 — source tree matches the verified RC3 archive
# Build the tree hash the same way the release archive was produced and
# compare it with the checksum recorded in FINAL_HANDOFF.md.
find . -path ./.git -prune -o -type f -print | sort \
  | xargs sha256sum | sha256sum
```

If `git rev-parse --abbrev-ref HEAD` is not `release/lumi-v1.0-rc3`, **stop** —
you are not deploying the reviewed branch. If D3 reports any file that is not
`i/lf`, stop: that shell script will fail on Debian with
`/bin/bash^M: bad interpreter`.

(ZIP path: there is no `.git`; use `sha256sum -c` from C-alt instead. That is the
strongest check available and it must print `OK`.)

---

## E. Initialise `.env`

```bash
cd /opt/hau-ai-video-studio

# E1 — generate .env (mode 0600, refuses to overwrite an existing file)
bash scripts/init-env.sh
# expect: Created .env. Edit HAROUTER_API_KEY locally if desired.

# E2 — confirm it exists, is private, and has a real token
ls -l .env                                  # expect: -rw-------
awk -F= '/^STUDIO_API_TOKEN=/{print length($2)" chars"}' .env
# expect: >= 44 chars (init-env.sh uses secrets.token_urlsafe(36))
```

`init-env.sh` needs `python3`. On Debian 12 install it if missing:

```bash
sudo apt-get install -y python3
```

`init-env.sh` fills only `STUDIO_API_TOKEN` and `N8N_ENCRYPTION_KEY`. Every
other key keeps its `.env.example` default.

**Never commit `.env`.** It is already in `.gitignore` and is mode `0600`.

---

## F. HAROUTER configuration (optional — this is gate G3)

Demo mode needs **no key** and makes **zero network calls**. Skip this section if
you want a fully offline install; `mode=harouter` will return `409` and never
silently fall back.

The key must never appear in a tracked file, a log, shell history or a chat
message. It is read only from the environment.

```bash
cd /opt/hau-ai-video-studio

# F1 — defaults already present after init-env.sh; verify without printing the key
grep -E '^(HAROUTER_BASE_URL|HAROUTER_MODEL|HAROUTER_DAILY_CALL_BUDGET)=' .env
# expect:
#   HAROUTER_BASE_URL=https://api.harouter.my.id/v1
#   HAROUTER_MODEL=deepseek-v4.1-flash-1214
#   HAROUTER_DAILY_CALL_BUDGET=200

# F2 — put the key on the HAROUTER_API_KEY= line yourself, in an editor.
#      Nothing after it: no quotes, no trailing comment, no trailing space.
nano .env
chmod 600 .env

# F3 — confirm the line is populated WITHOUT displaying it
awk -F= '/^HAROUTER_API_KEY=/{print "key length: "length($2)}' .env
# expect: key length: > 20

# F4 — reload the containers so the new environment is read
docker compose up -d api worker

# F5 — ask the API what it thinks of the provider
curl -s -H "Authorization: Bearer $(sed -n 's/^STUDIO_API_TOKEN=//p' .env | head -1)" \
     "http://127.0.0.1:$(sed -n 's/^STUDIO_PORT=//p' .env | head -1)/api/v1/system/health" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["provider"])'
```

Expected after F5: `configured: True`, and `state` is no longer `unconfigured`.

Expected **without** a key:
`{"configured": false, "reachable": false, "state": "unconfigured",
"detail": "HAROUTER_API_KEY is not set"}` — and creating a `mode=harouter` job
returns `409 Configure HAROUTER_API_KEY first`.

**Scope of HAROUTER:** the adapter calls `POST /chat/completions` and
`GET /models` only. It generates **storyboard text**. No model in the capability
registry claims image, audio or video output. **This project does not generate
video with HAROUTER and never claims to.**

### F-bounded — only if you authorise a small paid spend

A handful of calls, not a benchmark loop:

```bash
cd /opt/hau-ai-video-studio
TOKEN="$(sed -n 's/^STUDIO_API_TOKEN=//p' .env | head -1)"
PORT="$(sed -n 's/^STUDIO_PORT=//p' .env | head -1)"; PORT="${PORT:-8080}"

# 1. discover what the provider actually serves
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:$PORT/api/v1/models" | python3 -m json.tool | head -40

# 2. ONE AI storyboard (this is the paid call)
curl -s -X POST "http://127.0.0.1:$PORT/api/v1/storyboards" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"topic":"How artificial intelligence helps automate business processes",
       "language":"id","scenes":4,"mode":"harouter",
       "model":"deepseek-v4.1-flash-1214"}' | python3 -m json.tool | head -60

# 3. render it through the normal pipeline
#    (use the storyboard_id from step 2)
curl -s -X POST "http://127.0.0.1:$PORT/api/v1/jobs" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -H "Idempotency-Key: lxc-g3-bounded-1" \
  -d '{"storyboard_id":"<ID-FROM-STEP-2>","mode":"demo",
       "aspect":"9:16","resolution":"720p","template":"explainer","voice":"espeak"}'
```

Then poll `GET /api/v1/jobs/<id>` and check the artifact with `ffprobe` (see K).
`HAROUTER_DAILY_CALL_BUDGET=200` is a hard per-UTC-day ceiling; lower it in
`.env` if you want a tighter bound.

**If step 2 fails, report the error verbatim.** Do not substitute demo output and
call it an AI result.

---

## G. Deploy the core (api + worker)

```bash
cd /opt/hau-ai-video-studio

# G1 — read-only preflight: Docker, .env, compose config, resources
bash scripts/preflight.sh

# G2 — build and start; refuses a busy port, a readable .env, a short token,
#      or a compose.yaml that lost the 127.0.0.1 binding
bash scripts/deploy.sh
# expect: ==> API healthy on 127.0.0.1:8080
```

`deploy.sh` will **not** run if:

- `STUDIO_API_TOKEN` is shorter than 24 characters
- `.env` is readable by group/other (`chmod 600 .env`)
- port `STUDIO_PORT` (default 8080) is already listening
- `compose.yaml` no longer binds the API to `127.0.0.1`

Those are intentional refusals. Fix the cause; do not edit the script.

If the port is busy, pick another in `.env`:

```bash
sed -i 's/^STUDIO_PORT=.*/STUDIO_PORT=8090/' .env
bash scripts/deploy.sh
```

---

## H. Deploy n8n (optional)

```bash
cd /opt/hau-ai-video-studio

# H1 — n8n needs N8N_ENCRYPTION_KEY, already generated by init-env.sh.
awk -F= '/^N8N_ENCRYPTION_KEY=/{print "n8n key length: "length($2)}' .env
# expect: > 40

# H2 — start the automation overlay (api + worker + n8n)
docker compose -f compose.yaml -f compose.automation.yaml up -d

# H3 — wait, then confirm
docker compose ps
curl -s -o /dev/null -w 'n8n healthz: %{http_code}\n' http://127.0.0.1:5678/healthz
```

`N8N_ENCRYPTION_KEY` must stay stable: stored n8n credentials are encrypted with
it and become unreadable if it changes. Back it up with the rest of `.env`.

### H4 — import the six workflows

```bash
cd /opt/hau-ai-video-studio
for f in automation/n8n-*.json; do
  docker compose cp "$f" n8n:/home/node/"$(basename "$f")"
  docker compose exec n8n n8n import:workflow --input=/home/node/"$(basename "$f")"
done
```

All six import with `active: false`. Nothing schedules until you activate a
workflow in the n8n UI. The workflows read `STUDIO_API_URL` (default
`http://api:8000`) and `STUDIO_API_TOKEN` from the container environment, so no
token is embedded in the JSON.

### H5 — validate without n8n

```bash
python3 scripts/validate_workflows.py     # expect: 6/6 workflows valid
```

If a workflow reports `access to env vars denied`, the overlay was not used —
`N8N_BLOCK_ENV_ACCESS_IN_NODE=false` is set by `compose.automation.yaml`.

| Workflow | Purpose |
|---|---|
| `n8n-manual-video.json` | Queue a single job on demand |
| `n8n-daily-video.json` | One scheduled job per day |
| `n8n-batch-video.json` | Queue several topics in sequence |
| `n8n-job-monitor.json` | Poll job status and report progress |
| `n8n-failure-notify.json` | Notify on a failed job |
| `n8n-approved-delivery.json` | Deliver only after approval |

n8n is an ordinary authenticated API client. It cannot bypass job validation or
the queue.

---

## I. Health check

```bash
cd /opt/hau-ai-video-studio
bash scripts/health-check.sh
# expect:
#   api     : v1.0.0-rc2 (...)
#   worker  : 1 alive of 1
#   render  : ffmpeg=True ffprobe=True fps=24 threads=2
#   storage : ... MB of ... MB
#   health-check: PASS
```

This checks **behaviour**, not container state: a live worker, `ffmpeg` and
`ffprobe` inside the container, and storage headroom. A container can be `Up`
while the worker is dead, which would silently fail every job.

---

## J. MP4 smoke test (the gate that matters)

```bash
cd /opt/hau-ai-video-studio
bash scripts/smoke.sh
# expect: PASS <job-id> {... 'width': 720, 'height': 1280,
#          'video_codec': 'h264', ...}
```

`smoke.sh` queues a real job through the real queue, waits for it, and asserts
the resulting file with `ffprobe` — 720×1280, H.264, non-empty. It exits
non-zero on failure or timeout; it never reports a false PASS.

Verify the artifact independently:

```bash
cd /opt/hau-ai-video-studio
JOB=<job-id from smoke.sh>
docker compose exec -T worker ffprobe -v error \
  -show_entries "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt,sample_rate,channels" \
  -of json "/data/artifacts/$JOB/attempt-1/video.mp4"
```

A two-scene demo render took about 12 s on the development Docker host. **No LXC
timing has been measured** — treat that as a rough indication only.

---

## K. SSH tunnel (the only supported access path)

From your workstation, not the LXC:

```bash
ssh -N -L 8080:127.0.0.1:8080 "$SSH_USER@$LXC_IP"
```

Then open <http://127.0.0.1:8080> and paste `STUDIO_API_TOKEN` from `.env` on the
LXC. The token must be at least 24 characters.

Never publish the port. Never expose the app publicly. Do not change the
`127.0.0.1:` binding in `compose.yaml`.

For n8n, tunnel its port too:

```bash
ssh -N -L 8080:127.0.0.1:8080 -L 5678:127.0.0.1:5678 "$SSH_USER@$LXC_IP"
```

---

## L. Backup

```bash
cd /opt/hau-ai-video-studio

# L1 — default destination /var/backups/hau-studio
bash scripts/backup.sh

# L2 — or an explicit destination
bash scripts/backup.sh /mnt/other-disk/backups

# L3 — list what you have
ls -lh /var/backups/hau-studio/
```

`backup.sh` stops the worker first, copies the database with SQLite's online
backup API (no torn WAL), runs `PRAGMA integrity_check` **before** archiving, and
restarts the worker through a `trap` on every exit path including errors.

Back up `.env` separately — it holds `N8N_ENCRYPTION_KEY`, without which stored
n8n credentials are unreadable:

```bash
install -m 600 .env "/var/backups/hau-studio/env-$(date +%Y%m%d).bak"
```

### L4 — restore

```bash
cd /opt/hau-ai-video-studio
HAU_RESTORE_CONFIRM=yes bash scripts/restore.sh /var/backups/hau-studio/<stamp>.tar.gz
```

Restore stops **both** api and worker, moves the current data aside to
`/data/.pre-restore-<stamp>` inside the volume (**never deletes it**), verifies
integrity inside the container, then swaps the backup in.

---

## M. Update

```bash
cd /opt/hau-ai-video-studio

# M1 — fetch the new release first
cd /opt && scp "$SSH_USER@$LXC_IP:/tmp/..." .   # or upload the new ZIP here
cd /opt/hau-ai-video-studio

# M2 — update; backs up first and refuses if the backup fails
bash scripts/update.sh /opt/Hau_AI_Video_Studio_v1.0-RC3.zip
```

`update.sh` takes a pre-update backup, stops api **and** worker so no SQLite
writer is active, archives the tree it is replacing as
`../hau-ai-video-studio.previous-<stamp>`, applies the release, and rebuilds.
It never copies `.env`.

For a git-based install, update the same way you installed:

```bash
cd /opt/hau-ai-video-studio
git fetch origin release/lumi-v1.0-rc3
git log --oneline HEAD..origin/release/lumi-v1.0-rc3
bash scripts/backup.sh                       # always back up first
git merge --ff-only origin/release/lumi-v1.0-rc3
bash scripts/deploy.sh
```

---

## N. Rollback

```bash
cd /opt/hau-ai-video-studio

# N1 — no argument lists the available previous trees
bash scripts/rollback.sh

# N2 — roll back to one of them
bash scripts/rollback.sh ../hau-ai-video-studio.previous-<stamp>
```

**Rollback does not roll the database back.** Schema changes are additive, so an
older tree runs against a newer database. If you also need the data rolled back,
run `restore.sh` after `rollback.sh`.

For a git install:

```bash
cd /opt/hau-ai-video-studio
git log --oneline -5
# roll back to the previous RC3 commit (the verified archive content, before
# the .gitattributes / runbook commit a4f1dcf):
git checkout 2cfefc344a26f17a06b23184cf47714a2d308993
bash scripts/deploy.sh
```

Both `backup.sh` and `restore.sh` fail loudly if `PRAGMA integrity_check` is not
`ok`. There is no "check skipped, assuming fine" path.

---

## Appendix — gate status after you finish

| Gate | Clears when |
|---|---|
| **G8 — LXC deployment** | J (`smoke.sh`) prints `PASS` and the `ffprobe` in J shows 720×1280 H.264 |
| **G3 — live HAROUTER** | F5 reports `configured: true` **and** the bounded test in F-bounded returns a schema-valid storyboard you authorise the spend for |

Until both pass, the release is **RC3**, not FINAL. Neither gate can be cleared
from the development host: G8 needs your infrastructure, G3 needs your key and
your authorisation.

## Appendix — what was actually verified, and where

Everything below was run against an **isolated local Docker stack**
(project `lumiverify`, ports 8095/5695), not against an LXC.

| Check | Result |
|---|---|
| `health-check.sh` | PASS — worker 1 alive of 1, ffmpeg+ffprobe, 24 fps |
| Full pipeline render, demo mode | PASS — 4 scenes, 9:16, 720p, Indonesian |
| Independent `ffprobe` of the artifact | PASS — H.264 720×1280 yuv420p @24fps, AAC 48 kHz mono, 25.856 s |
| Independent loudness (`loudnorm`) | PASS — −17.22 LUFS, TP −1.15 dBTP |
| App QC report | PASS — 12/12 checks, 0.0 s A/V drift, 0.0 black-frame ratio |
| Browser E2E (Playwright, desktop + mobile) | PASS — 34/34 |
| MCP integration (22 tools checks) | PASS — 22/22 |
| n8n workflows validated | PASS — 6/6 |
| n8n import + one end-to-end execution | PASS — 6/6 imported, 0 active, job `succeeded` |
| Unit + integration suite | PASS — 75/75 |
| Error-handling matrix (mock transport) | PASS — 12/12 |
| Missing-key path | PASS — `409 Configure HAROUTER_API_KEY first`, no silent fallback |

**Not verified, and not claimed:** any LXC timing, any live HAROUTER latency,
token or cost figure, and any native generative video (unavailable by design —
the adapter reports `available: false`).
