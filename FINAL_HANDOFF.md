# Hau AI Video Studio — Final Handoff

**Verdict: RC3 — release-candidate quality, not FINAL.**
Two mandatory gates remain BLOCKED (live HAROUTER, LXC deployment) and both need
your infrastructure or your authorisation. Everything that could be verified on
this host is verified. Nothing was deployed, pushed or published.

**Date:** 26 December 2026 (WIB)

> This file is deliberately **not** inside the release archive. It records the
> SHA-256 of that archive, so embedding it would make the hash self-referential
> and impossible to satisfy. Keep it next to the ZIP.

---

## 1. Artifact

| | |
|---|---|
| **ZIP (exact path)** | `C:\laragon\www\hau-ai-video-studio\Hau_AI_Video_Studio_v1.0-RC3.zip` |
| **Sidecar** | `C:\laragon\www\hau-ai-video-studio\Hau_AI_Video_Studio_v1.0-RC3.zip.sha256` |
| **SHA-256** | `3c16dea5f97011a8a5bc565899d8c17dd3dcf83e740ec1913baabf676c44c2d4` |
| Size | 20.43 MB |
| Files | 243 |
| Application version | `1.0.0-rc2` (RC3 changes packaging, scripts and docs only) |
| Image tag | `hau-video-studio:1.0-rc2` — fixed in `compose.yaml`, and *not* the archive version |

Verify before doing anything else:

```bash
sha256sum -c Hau_AI_Video_Studio_v1.0-RC3.zip.sha256
# expect: Hau_AI_Video_Studio_v1.0-RC3.zip: OK
```

On Windows PowerShell:

```powershell
(Get-FileHash Hau_AI_Video_Studio_v1.0-RC3.zip -Algorithm SHA256).Hash.ToLower()
# expect: 3c16dea5f97011a8a5bc565899d8c17dd3dcf83e740ec1913baabf676c44c2d4
```

### Why RC3 exists

RC2 was frozen and audited against its own archive. The working tree was
byte-identical to the RC2 ZIP (243/243 files), so its browser and MCP results
still hold. Three defects were found and fixed, so a new archive was required:

| Fix | Consequence if unfixed |
|---|---|
| `update.sh` and `rollback.sh` did not copy `.dockerignore` | An install created from RC1 has no `.dockerignore`, so updating it would leave the build context including `.env` and `data/` — precisely the files the release excludes. Reproduced, then fixed. |
| Two docs claimed 242 files | The archive has 243. An operator checking the number would have found a discrepancy. |
| `SECURITY_REVIEW.md` justified the Pillow advisory by "`ImageMath` is unused" | Replaced with a full reachability analysis (§6). Conclusion unchanged (Low), evidence now real. |

### Preserved artifacts (do not delete)

| Artifact | SHA-256 |
|---|---|
| `Hau_AI_Video_Studio_v1.0-RC2.zip` | `22fdca61e3e11ed873ac71f562be029d4d1bb07ef2348b25209e0778620b6d0c` |
| `_baseline/Hau_AI_Video_Studio_v1.0-RC.zip` (RC1 rollback baseline) | `1be4e688d7c4cfb8516e8ffdbbdccc454d7b37daa7b50d5cef604cdf43dbea7a` |

Both were re-verified unchanged during this review.

---

## 2. Remaining blockers

| Gate | Status | What is needed to clear it |
|---|---|---|
| **G3 — live HAROUTER** | **BLOCKED** | A `HAROUTER_API_KEY` in the runtime environment **and** your authorisation for a bounded paid spend. No key exists here; paid calls were never authorised. No latency, token or cost figure is claimed. |
| **G8 — LXC deployment** | **BLOCKED** | Host access and deploy authorisation. The procedure is verified; the deployment was not performed. |
| Native generative video | **Unavailable by design** | No GPU, no verified provider. The adapter honestly reports `available: false` and returns `409`. Not a mandatory gate. |
| Piper / Indonesian neural voice | **Not installed** | Requires ONNX voice models; downloading them was not authorised. |
| Pillow CVE-2026-137940 | **Accepted, Low** | No fixed release exists. Unreachable here (§6). Re-check when Pillow ships a fix. |

**G3 is the highest-value blocker.** The adapter is limited to `POST
/chat/completions` and `GET /models`; no model in the capability registry claims
image, audio or video output. **HAROUTER is used only to generate storyboard
text. This project does not generate video with HAROUTER and never claims to.**

---

## 3. Required LXC specifications

- **OS:** Debian 12 (bookworm) or equivalent
- **CPU:** ≥ 2 vCPU
- **RAM:** ≥ 2 GB
- **Disk:** ≥ 10 GB free
- **Docker:** 24+ with Compose v2
- **Proxmox:** container config must allow Docker — `features: nesting=1`
- **Do not run the container privileged.**

Every published port binds to `127.0.0.1` only, enforced by `compose.yaml` and
re-checked by `deploy.sh`. Default `STUDIO_PORT=8080`. Confirm the port is free
first — `deploy.sh` refuses to start if it is already in use.

---

## 4. Install

```bash
# 1. copy the artifact to the LXC
scp Hau_AI_Video_Studio_v1.0-RC3.zip Hau_AI_Video_Studio_v1.0-RC3.zip.sha256 USER@LXC_IP:/opt/

# 2. verify, then extract
ssh USER@LXC_IP
cd /opt
sha256sum -c Hau_AI_Video_Studio_v1.0-RC3.zip.sha256
unzip Hau_AI_Video_Studio_v1.0-RC3.zip
cd hau-ai-video-studio

# 3. generate .env (mode 0600, refuses to overwrite an existing one)
bash scripts/init-env.sh

# 4. check Docker, .env and resources (read-only)
bash scripts/preflight.sh

# 5. build and start api + worker, wait for health
bash scripts/deploy.sh

# 6. assert a live worker and a working render toolchain
bash scripts/health-check.sh

# 7. queue a real job and verify the resulting MP4
bash scripts/smoke.sh
```

Expected: `deploy.sh` prints `API healthy on 127.0.0.1:8080`;
`health-check.sh` prints `health-check: PASS`; `smoke.sh` prints `PASS <job-id>`
with `width=720 height=1280 video_codec=h264`.

`docker compose build` tags the image `hau-video-studio:1.0-rc2`, taken from
`compose.yaml`. That tag is intentionally not bumped to `rc3`: RC3 contains no
application-code change, so the image is the same one RC2 verified.

---

## 5. HAROUTER configuration (G3)

The key must never appear in a tracked file, a log, a shell history line or a
chat message. It is read only from the environment:

```
HAROUTER_BASE_URL=https://api.harouter.my.id/v1
HAROUTER_MODEL=deepseek-v4.1-flash-1214
HAROUTER_DAILY_CALL_BUDGET=200
# Fill this in on the host only. Never commit it, log it or paste it in chat.
HAROUTER_API_KEY=
```

Put the value on the `HAROUTER_API_KEY=` line with nothing after it — no
trailing comment, no quotes, no trailing spaces.

On the LXC, edit `/opt/hau-ai-video-studio/.env` (created by `init-env.sh`,
already `0600`) and paste the key after `HAROUTER_API_KEY=`. Then:

```bash
cd /opt/hau-ai-video-studio
chmod 600 .env
docker compose up -d api worker          # reload the environment
curl -s -H "Authorization: Bearer $(sed -n 's/^STUDIO_API_TOKEN=//p' .env | head -1)" \
     http://127.0.0.1:8080/api/v1/system/health \
  | python3 -c 'import json,sys; p=json.load(sys.stdin)["provider"]; print(p)'
# expect: {'configured': True, ...}  and state no longer "unconfigured"
```

Without a key the same endpoint reports
`{"configured": false, "state": "unconfigured", "detail": "HAROUTER_API_KEY is not set"}`
and creating a `mode=harouter` job returns `409 Configure HAROUTER_API_KEY first`.
It never silently falls back to demo content. Demo mode makes zero network calls
and needs no key.

**Bounded G3 test, once you authorise spend** (a handful of calls, not a
benchmark loop): `GET /models` → one chat completion → one structured storyboard
generation → validate the storyboard against the schema → one AI-assisted render
→ verify the MP4 with `ffprobe`. Treat generated content as data; never execute
it.

---

## 6. Pillow CVE-2026-137940 — accepted, with evidence

`pip-audit` reports exactly one finding: **Pillow 13.0.0, CVE-2026-137940**
(GHSA-rr9w-vmjp-9cg9). No fixed release exists — 13.0.0 is still the newest on
PyPI. The advisory's PoC was run here and **does** crash the interpreter
(exit `0xC0000094`, hardware divide exception), so the finding is real.

It requires **all three** conditions, and all three are blocked in this
codebase:

1. **An `ImageMath` divide/modulo call** — never made. `ImageMath` is not
   imported by this project, and not by any installed package either.
2. **A mode-`I` image containing `INT32_MIN`** — only obtainable from a crafted
   TIFF. TIFF is not in the magic-byte table, not in `ALLOWED_IMAGE`
   (`png`, `jpeg`, `webp`), and is rejected by `classify()` **before** Pillow
   opens the file. Verified by pushing a crafted mode-`I` TIFF through the real
   upload gate: rejected.
3. **A `-1` divisor** — only exists inside an `ImageMath` expression.

The ordering in `store_upload()` is what enforces this: `classify()` runs at
line 209, `inspect()` (the only Pillow decode) at line 213. Assets reach the
renderer only from the validated store, so render-side `Image.open` calls also
only see vetted files.

**Isolation rules to keep it that way:**

- Do not add TIFF (or any mode-`I` producer) to `ALLOWED_IMAGE`.
- Do not introduce an `ImageMath` call.
- Keep the API bound to `127.0.0.1` and reached through an SSH tunnel (§8).
- Re-read `docs/SECURITY_REVIEW.md` §14 before either change.

Residual risk is Low and bounded to a crash, not code execution. Two
defence-in-depth gaps are recorded but deliberately not fixed under freeze:
`Image.MAX_IMAGE_PIXELS` is applied per-call rather than at import, so
render-side `Image.open` runs without the cap; and a PNG bomb that passes
`verify()` could still spike worker memory to the container limit. Neither is
reachable without condition 2 above.

---

## 7. n8n setup (optional)

Six workflows ship in `automation/`, all **inactive**. They are ordinary
authenticated API clients — they cannot bypass job validation or the queue.

```bash
cd /opt/hau-ai-video-studio

# N8N_ENCRYPTION_KEY is generated by init-env.sh. Keep it stable: stored
# n8n credentials are encrypted with it and become unreadable if it changes.
docker compose -f compose.yaml -f compose.automation.yaml up -d
```

Then, in the n8n UI at `http://127.0.0.1:5678` (tunnel it, never expose it):

1. Create a credential of type **Header Auth**: name `Authorization`,
   value `Bearer <STUDIO_API_TOKEN from .env>`.
2. Import each file from `automation/` and attach that credential.
3. Leave them **inactive** until you have run one manually.

| Workflow | Purpose |
|---|---|
| `n8n-manual-video.json` | Queue a single job on demand |
| `n8n-daily-video.json` | One scheduled job per day |
| `n8n-batch-video.json` | Queue several topics in sequence |
| `n8n-job-monitor.json` | Poll job status and report progress |
| `n8n-failure-notify.json` | Notify on a failed job |
| `n8n-approved-delivery.json` | Deliver only after approval |

Validate them without n8n:

```bash
python3 scripts/validate_workflows.py     # expect: 6/6 workflows valid
```

---

## 8. Smoke test and access

```bash
cd /opt/hau-ai-video-studio
bash scripts/health-check.sh    # expect: health-check: PASS
bash scripts/smoke.sh           # expect: PASS <job-id> {... 'width': 720, ...}
```

A two-scene demo render took about 12 s **on this Docker host**. No LXC timing
has been measured — treat that figure as a rough indication only.

**Access — always through a tunnel.** Never publish the port, never expose the
app publicly:

```bash
ssh -N -L 8080:127.0.0.1:8080 USER@LXC_IP
```

Then open <http://127.0.0.1:8080> and paste `STUDIO_API_TOKEN` from `.env`.
The token must be at least 24 characters; `deploy.sh` enforces this.

---

## 9. Backup, restore and rollback

```bash
cd /opt/hau-ai-video-studio

# BACKUP — stops the worker, takes an online SQLite backup, verifies it,
# archives, then restarts the worker (even on error).
bash scripts/backup.sh                          # -> /var/backups/hau-studio/<stamp>.tar.gz
bash scripts/backup.sh /mnt/other-disk/backups  # or an explicit destination

# RESTORE — stops ALL SQLite writers, moves current data aside (never deletes),
# verifies integrity inside the container, restores, restarts.
HAU_RESTORE_CONFIRM=yes bash scripts/restore.sh /var/backups/hau-studio/<stamp>.tar.gz

# UPDATE to a newer archive — backs up first, stops writers, archives the
# current tree, applies the release, rebuilds. Refuses if the backup fails.
bash scripts/update.sh /opt/Hau_AI_Video_Studio_v1.0-RC3.zip

# ROLLBACK the code to a previous tree (no argument lists the available trees).
bash scripts/rollback.sh ../hau-ai-video-studio.previous-<stamp>
```

Important properties, verified:

- **Restore never deletes.** Current data moves to `/data/.pre-restore-<stamp>`
  inside the volume. If the restore fails, the previous state is still on disk.
- **Rollback does not roll the database back.** Schema changes are additive, so
  an older tree runs against a newer database. If you need the data rolled back
  too, run `restore.sh` after `rollback.sh`.
- **Both restore and backup fail loudly** if `PRAGMA integrity_check` is not
  `ok`. There is no "check skipped, assuming fine" path.

To recover from the RC1 baseline:

```bash
bash scripts/restore.sh /path/to/Hau_AI_Video_Studio_v1.0-RC.zip-backup.tar.gz
```

---

## 10. Freeze review — what was checked, and what was not

**Audited during this freeze (no source change unless listed in §1):**

| Check | Result |
|---|---|
| RC2 archive + sidecar | **PASS** — digest matched, 243/243 files |
| Working tree vs RC2 archive | **PASS** — byte-identical, zero drift |
| Unit + integration suite | **PASS** — 75/75 |
| n8n workflows | **PASS** — 6/6 valid |
| All nine deployment scripts, `bash -n` | **PASS** — 9/9 |
| Script invariants (secrets, volume safety, restore, integrity, loopback) | **PASS** — see below |
| HAROUTER runtime key | **ABSENT** — G3 remains BLOCKED; no-key path returns `409` |
| Adapter endpoint surface | **PASS** — only `/chat/completions` + `/models`; no model claims video |
| Pillow advisory reachability | **PASS (Low)** — all three exploit conditions blocked (§6) |
| RC1 baseline preserved | **PASS** — digest unchanged |

**Script invariants confirmed by reading each script in full:**

- `init-env.sh` — `umask 077`, refuses to overwrite, `secrets.token_urlsafe(36)`.
- `deploy.sh` — rejects `.env` readable by others, requires a ≥24-char token,
  greps `compose.yaml` for the loopback binding and refuses to deploy without it,
  refuses a busy port.
- `backup.sh` — online `.backup` API (no torn WAL), integrity check **before**
  archiving, worker restarted via `trap EXIT` on every path.
- `restore.sh` — requires explicit confirmation, stops api **and** worker, moves
  data aside rather than deleting, verifies integrity inside the container.
- `update.sh` / `rollback.sh` — back up first, stop writers before touching the
  database, archive the tree being replaced, never copy `.env`.
- `health-check.sh` — checks behaviour (live worker, ffmpeg, ffprobe, storage
  headroom), not container status.
- `smoke.sh` / `smoke.py` — renders a real job and asserts the MP4 is 720×1280
  H.264. It exits non-zero on failure or timeout; it never reports a false PASS.

**Not done, and not claimed:**

- No deployment to any LXC. No push, no publish, no registry upload.
- No live HAROUTER call — no key, spend not authorised.
- No re-run of the browser E2E (34/34) or MCP (22/22) suites: they were verified
  against RC2, and the tree was byte-identical, so those results still hold.
  RC3's changes touch two shell scripts and documentation only.
- No native generative video. No GPU, no verified provider.

---

## Next action

1. Verify the ZIP digest (§1).
2. Deploy to the LXC (§4) and run the smoke test (§8).
3. To clear G3: add `HAROUTER_API_KEY` to `.env` on the host (§5) and authorise a
   bounded spend, then run the bounded test in §5.

Until steps 2 and 3 are done, this release is **RC3**, not FINAL.
