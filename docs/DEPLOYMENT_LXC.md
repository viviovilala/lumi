# Deploying on a Linux LXC

Target: one Debian 12 LXC container on the operator's own Proxmox host, running
the release archive with Docker Compose.

> **Status of this document.** The commands below were validated against the
> actual release artifacts: `docker compose config` accepts both files, the
> image builds, and the full stack (api + worker + n8n) ran end to end on a
> Docker host during the release build. They were **not** run on the operator's
> LXC, because that host was not accessible and deployment was not authorised.
> Treat this as a verified procedure for a verified artifact, not as a
> completed deployment.

## Scripts

Nine scripts in `scripts/` drive the lifecycle. They were syntax-checked
(`bash -n`) but not executed on an LXC, because no host was available. Read each
one before running it; none of them edits `.env`, changes a port binding,
deletes a volume or touches host security settings.

| Script | What it does |
|---|---|
| `preflight.sh` | Checks Docker, Compose, `.env` and compose config; prints storage, memory, CPU |
| `init-env.sh` | Writes `.env` with random `STUDIO_API_TOKEN` and `N8N_ENCRYPTION_KEY` (`0600`), refusing to overwrite |
| `deploy.sh` | Validates `.env` permissions and binding, builds, starts `api` + `worker`, waits for health |
| `health-check.sh` | Asserts `/health`, a live worker, ffmpeg/ffprobe and storage headroom |
| `smoke.sh` | Queues a real job through the API and verifies the MP4 |
| `backup.sh` | Stops the worker, copies SQLite via online backup, archives `/data`, restarts the worker |
| `restore.sh` | Stops api + worker, verifies the backup, moves current `/data` aside (never deletes), restores |
| `update.sh` | Backs up, stops writers, archives the current tree, applies a newer release archive, restarts |
| `rollback.sh` | Swaps a previous tree back in, rebuilds and restarts (database is not rolled back) |

Typical first deploy:

```bash
bash scripts/init-env.sh
bash scripts/preflight.sh
bash scripts/deploy.sh
bash scripts/health-check.sh
bash scripts/smoke.sh
```

---

## 1. Prerequisites

On the LXC:

- Debian 12 (bookworm) or equivalent.
- Docker Engine 24+ with the Compose v2 plugin.
- ≥ 2 vCPU, ≥ 2 GB RAM, ≥ 10 GB free disk.
- Outbound HTTPS to `docker.io` and `docker.n8n.io` for the initial pull.

Nested Docker inside LXC depends on how the container is configured. The LXC
must allow the required kernel features; do **not** run the LXC privileged as a
shortcut. A typical working configuration on the Proxmox host:

```
features: nesting=1
```

If Docker fails to start inside the LXC, the cause is almost always a missing
`nesting=1` or an AppArmor profile restriction — fix that at the host level
with your normal change process. Nothing in this project requires weakening host
security.

Check:

```bash
docker --version
docker compose version
free -h
df -h /
```

---

## 2. Unpack and configure

```bash
unzip Hau_AI_Video_Studio_v1.0-RC.zip
cd hau-ai-video-studio
```

Generate the environment file. This creates `.env` with random secrets and
locks its permissions to `600`:

```bash
bash scripts/init-env.sh
```

The script fills in:

- `STUDIO_API_TOKEN` — operator token, ≥ 24 characters (the API refuses to start
  with anything shorter).
- `N8N_ENCRYPTION_KEY` — only used if you run the n8n overlay.

Verify `.env` is not world-readable and is not tracked:

```bash
ls -l .env          # should be -rw------- 
grep -c . .gitignore >/dev/null 2>&1 || true
```

Edit `.env` locally if you want to change defaults. Do **not** paste the token
into a chat, a ticket or a screenshot. Retrieve it when you need it with:

```bash
grep '^STUDIO_API_TOKEN=' .env
```

### Settings worth reviewing before first start

| Variable | Default | Notes |
|---|---|---|
| `STUDIO_PORT` | `8080` | Change it if 8080 is taken on the LXC. |
| `STORAGE_LIMIT_MB` | `4096` | Jobs are refused once used storage exceeds this. |
| `MAX_PENDING_JOBS` | `15` | Queue depth before new jobs get `429`. |
| `HAROUTER_API_KEY` | empty | Leave empty for a fully offline demo. |
| `HAROUTER_DAILY_CALL_BUDGET` | `200` | Hard ceiling on paid calls per UTC day. |
| `ALLOW_REMOTE_ASSETS` | `false` | Keep false unless you have applied the DNS-rebinding fix in `SECURITY_REVIEW.md` §7. |
| `CAPTION_MODE` | `burn` | `card`, `burn`, `both` or `none`. |
| `FFMPEG_THREADS` | `2` | Match to the worker's CPU allocation. |

`STUDIO_ALLOW_UNAUTH_LOCAL` must stay `false`. Setting it to `true` disables
authentication entirely and is only for local development.

---

## 3. Preflight

```bash
bash scripts/preflight.sh
```

This checks that Docker is reachable, that `.env` exists and that
`STUDIO_API_TOKEN` is set and long enough, before anything is built.

---

## 4. Build and start

The base stack is the API and one worker. That is all the demo needs.

```bash
docker compose up -d --build api worker
docker compose ps
```

Both services should reach `Up … (healthy)`. The API healthcheck polls
`/health` inside the container; the worker has no published port.

Watch startup:

```bash
docker compose logs --tail=40 api
```

A healthy start logs `startup` with the API version and does not repeat a
`RuntimeError` about the token. If you see:

```
Set STUDIO_API_TOKEN to at least 24 random characters
```

then `.env` is missing, unread or has a short token. Fix `.env` and restart.

### Optional: the n8n automation overlay

Only if you want the scheduled workflows:

```bash
docker compose -f compose.yaml -f compose.automation.yaml up -d
```

This overlay adds n8n on `127.0.0.1:${N8N_PORT}` and requires
`N8N_ENCRYPTION_KEY` to be set. It also sets `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`,
because the workflows read `STUDIO_API_TOKEN` and `STUDIO_API_URL` from the
environment at run time — that is how they avoid embedding a secret.

Without the overlay, `docker compose config` on `compose.yaml` alone does not
need the n8n key, and a missing key is not an error.

---

## 5. Smoke test

```bash
bash scripts/smoke.sh
```

This queues a real 2-scene demo job, waits for it to finish and asserts the QC
artifact reports H.264 at 720×1280. It prints `PASS <job-id>` with the QC
summary on success.

Then verify the artifact yourself rather than trusting the job status:

```bash
JOB=$(docker compose exec -T api sh -c 'ls -1 /data/artifacts | tail -1')
docker compose exec -T api \
  ffprobe -v error -show_entries stream=codec_name,width,height,sample_rate \
  -of default=nw=1 "/data/artifacts/$JOB/latest/video.mp4"
```

Expected: `codec_name=h264`, `width=720`, `height=1280`, and an AAC stream with
a sample rate.

---

## 6. Access from your workstation

The API binds to `127.0.0.1` on the LXC, so it is not reachable from the network.
Open an SSH tunnel:

```bash
ssh -N -L 8080:127.0.0.1:8080 USER@LXC_IP
```

Then open <http://localhost:8080> and enter `STUDIO_API_TOKEN` from `.env`. The
UI keeps it in page memory only; it is not stored in the browser.

If `STUDIO_PORT` was changed, tunnel that port instead:
`-L <port>:127.0.0.1:<port>`.

### Never expose the port directly

Do not change the compose files to bind `0.0.0.0`. The application does not
terminate TLS, and the token would travel in clear text. If you need wider
access, put a TLS reverse proxy in front and restrict it, and enable HSTS there.

---

## 7. Using HAROUTER (optional)

The studio works fully offline with `mode: "demo"`. HAROUTER is only ever asked
for **storyboard text** through its chat-completions endpoint. No image, audio
or video generation has been verified on it, and the code never requests those.

To enable it:

```bash
# edit .env locally, add your key
HAROUTER_API_KEY=...
```

```bash
docker compose up -d api worker
```

Then check the capability registry before trusting it:

```bash
TOKEN=$(grep '^STUDIO_API_TOKEN=' .env | cut -d= -f2-)
curl -s -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8080/api/v1/models | python3 -m json.tool
```

Every model should report `"video": false`. If a probe has not succeeded for a
capability, it stays `false` or `"unverified"` — the studio will not claim a
capability it has not verified. This is deliberate.

---

## 8. Importing the n8n workflows

Only with the automation overlay running.

```bash
# copy the workflow files into the n8n container
for f in automation/n8n-*.json; do
  docker compose cp "$f" n8n:/home/node/"$(basename "$f")"
  docker compose exec n8n n8n import:workflow --input=/home/node/"$(basename "$f")"
done
```

All six import with `active: false`. Nothing schedules until you activate a
workflow in the n8n UI. The workflows read `STUDIO_API_URL` (default
`http://api:8000`) and `STUDIO_API_TOKEN` from the container environment, so no
token is embedded in the JSON.

Validate the files without an n8n instance:

```bash
python3 scripts/validate_workflows.py
```

Expect `6/6 workflows valid`.

**Important:** the workflows need `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` to read
environment variables. The overlay sets this. If you run n8n some other way and
see `access to env vars denied`, that is the cause.

---

## 9. MCP server

The MCP server is a stdio client of the API. It is not a network service; you
run it locally and it talks to the API.

```bash
pip install -r requirements-mcp.txt
export STUDIO_API_URL=http://127.0.0.1:8080
export STUDIO_API_TOKEN=...        # from .env, never hard-coded
python automation/mcp_server.py
```

Point your MCP client at that command. Its 14 tools map one-to-one onto REST
calls; there is no shell, filesystem or arbitrary-URL tool.

---

## 10. Routine operations

### Check health

```bash
TOKEN=$(grep '^STUDIO_API_TOKEN=' .env | cut -d= -f2-)
curl -s -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8080/api/v1/system/health | python3 -m json.tool
```

Confirm `worker.healthy` is `true` and `provider.state` matches your intent
(`unconfigured` offline, `ok` with a key).

### View logs

```bash
docker compose logs -f api worker
docker compose logs -f n8n        # only with the overlay
```

Container logs are capped at 10 MB × 3 files, so they cannot fill the disk.

### Back up

```bash
mkdir -p /var/backups/hau-studio
docker compose stop worker
docker compose exec -T api \
  sqlite3 /data/jobs.sqlite3 ".backup '/data/backup.sqlite3'"
docker compose cp api:/data/backup.sqlite3 /var/backups/hau-studio/jobs-$(date +%F).sqlite3
docker compose start worker
```

Also back up `data/artifacts/` and `data/assets/` if you need to keep rendered
output and uploads. See `ROLLBACK.md` for restore.

### Purge old data

```bash
# preview
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8080/api/v1/system/purge?days=90&dry_run=true" | python3 -m json.tool

# apply
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8080/api/v1/system/purge?days=90&dry_run=false" | python3 -m json.tool
```

Every purge writes an `audit` row.

### Rotate the token

```bash
# 1. new token
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
# 2. put it in .env as STUDIO_API_TOKEN
# 3. restart
docker compose up -d api worker
# 4. update every client that used the old token
```

Only the audit actor label is tied to the token; rotation loses no data.

---

## 11. Updating to a newer release

```bash
# back up first (section 10)
docker compose down
unzip -o Hau_AI_Video_Studio_<new>.zip -d /tmp/new-release
# keep your .env and data/
cp -r /tmp/new-release/hau-ai-video-studio/. .
docker compose up -d --build api worker
```

The database schema upgrades in place: `db.init()` applies additive
`ALTER TABLE … ADD COLUMN` migrations and keeps every existing row. See
`DATABASE_SCHEMA.md` §3.

---

## 12. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| API container restarts repeatedly | `STUDIO_API_TOKEN` missing or < 24 chars | Set it in `.env`; it must be ≥ 24 characters |
| `429 quota_exceeded` on a new job | Queue full or storage full | Wait for jobs to finish, or purge old data |
| Job fails at `render` with `stage_timeout` | Render exceeded `STAGE_TIMEOUT_SECONDS` | Raise the limit or lower `MAX_SCENE_SECONDS` |
| `409 capability_unavailable` | Requested a mode whose provider is not configured | Set `HAROUTER_API_KEY`, or use `mode: "demo"` |
| n8n workflow: `access to env vars denied` | `N8N_BLOCK_ENV_ACCESS_IN_NODE` is true | Use the automation overlay, which sets it false |
| n8n workflow returns 401 | The header was built outside the expression | Use the shipped workflows; `scripts/validate_workflows.py` catches this |
| No voice in the video | No TTS engine installed | Install `espeak-ng` (Debian) or Piper with a voice model |
| Subtitles overlap the progress bar | Should not happen; `margin_v` is 14 % | Report it with the job id |
| Docker will not start in the LXC | Nested Docker not permitted | Enable `nesting=1` on the LXC with your normal change process |

---

## 13. What this deployment does not do

Stated plainly so nothing is assumed:

- It does **not** generate video with an AI model. It produces motion graphics
  from a storyboard. Native text-to-video is unavailable.
- It does **not** fetch stock media. You upload assets with a licence
  declaration; remote import is off by default.
- It does **not** ship music or voice models. Voice is limited to local engines
  present on the system (espeak-ng in the container; piper if you supply ONNX
  models).
- It does **not** expose the API beyond `127.0.0.1` unless you deliberately
  change the bind and accept the risk.
