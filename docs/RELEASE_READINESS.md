# Release Readiness Checklist — v1.0.0-rc3

Status as of 26 December 2026. This checklist separates what was verified on
this artifact from what requires the operator's infrastructure or authorization.

The application reports its own version as `1.0.0-rc2`: RC3 changes packaging,
the deployment scripts and documentation only, not the application code. See
`docs/FINAL_REPORT.md` §12 for the exact RC2 → RC3 delta.

Legend: **[x]** done and verified · **[ ]** not done · **[~]** done with a stated limit

---

## 1. Code and tests

- [x] All modules import and compile (21 modules).
- [x] JavaScript passes `node --check`.
- [x] All 9 shell scripts pass `bash -n`.
- [x] 75/75 unit and integration tests pass.
- [x] Real FFmpeg renders verified with `ffprobe` at 720×1280 and 1920×1080.
- [x] Captions verified in card, burn, both and none modes.
- [x] Subtitles emitted as SRT, VTT and ASS, with identical line breaks.
- [x] Frames inspected visually for legibility and safe areas (6 samples × 5 frames, 7 templates × 4 frames).
- [x] All 7 templates render a real MP4 and pass QC.
- [x] Two real bugs found by testing were fixed (n8n expression, `neverError`).
- [x] Worker ghost-row bug found and fixed, with a regression test.
- [x] Dead `RENDER_WORKERS` setting removed rather than left misleading.
- [x] Dead `db.latest_dir` helper removed (it resolved the current attempt, not the producing one).
- [x] Short high-crest narration no longer attenuated to −53 LUFS; regression test.

## 2. Security

- [x] Bearer token compared in constant time.
- [x] Boot refuses to start with a token under 24 characters.
- [x] Two-token model: operator and optional read-only.
- [x] Fails closed when no token is supplied.
- [x] All ports bind to `127.0.0.1` by default, verified with `docker compose config`.
- [x] Security headers on every response, including a strict CSP.
- [x] `/docs` and `/openapi.json` disabled.
- [x] No secret in tracked files, logs, tests or reports.
- [x] `.env` excluded from git and the Docker build context.
- [x] Uploads validated by magic bytes and re-parsed with Pillow/ffprobe.
- [x] Licence header required on every upload.
- [x] Remote asset import off by default, with an allowlist and SSRF guards.
- [x] Path traversal tests pass.
- [x] Container runs as non-root, `cap_drop: ALL`, `no-new-privileges`.
- [x] `SECURITY_REVIEW.md` written with eight findings, none high or critical.
- [x] `pip-audit` run; `mcp` 1.29.0 → 1.30.0 cleared five advisories.
- [~] Pillow 13.0.0 CVE-2026-137940 — no fixed release exists; `ImageMath` is not
  used by this project. Recorded as an accepted low-risk finding.
- [x] DNS rebinding against an allowlisted host — **fixed** (S1). DNS is resolved
  once, every answer must be public, the connection is pinned to the validated
  IP, and each redirect is re-validated. Covered by `SsrfHardeningTests`.
- [x] `scripts/deploy.sh` refuses a world-readable `.env`, a short token, and any
  `compose.yaml` that stops binding the API to `127.0.0.1`.

## 3. Queue and data integrity

- [x] Atomic job claim, tested.
- [x] Lease expiry recovery, tested.
- [x] Attempt isolation, tested.
- [x] Idempotency: 202 new, 200 replay, 409 conflict, tested.
- [x] Cancellation for queued and running jobs, tested.
- [x] Retry creates a new attempt, tested.
- [x] Queue and storage quotas enforced.
- [x] Schema migrates a v0.1 database in place, additively.
- [x] Backup and restore drilled; 19 jobs preserved; worker resumed.

## 4. Container and deployment artifacts

- [x] Image builds: `hau-video-studio:1.0-rc2`.
- [x] **The released ZIP itself was extracted to a clean directory and re-verified:**
  - [x] 243 files, no `.env`, `data/`, `_baseline`, `docs/e2e`, `__pycache__` or `.pyc`.
  - [x] 75/75 unit tests pass from the extracted copy.
  - [x] 6/6 workflows valid from the extracted copy.
  - [x] `docker build` succeeds from the extracted copy.
  - [x] Stack starts healthy from the extracted copy (api healthy, worker registered within 8 s).
  - [x] `compose.yaml` and `compose.yaml` + `compose.automation.yaml` both parse; port published on `127.0.0.1`.
  - [x] Real render from the extracted copy: 12.03 s, 720×1280, H.264 + AAC, 12/12 QC checks, `ffprobe`-verified.
  - [x] Backup and restore drilled against the extracted copy; the restored MP4 downloads and probes correctly.
- [x] Base stack (`compose.yaml`) needs only `STUDIO_API_TOKEN`.
- [x] Automation overlay requires `N8N_ENCRYPTION_KEY`, as intended.
- [x] Stack starts healthy: api, worker, n8n.
- [x] FFmpeg, ffprobe, eSpeak NG, DejaVu fonts and sqlite3 present in the image.
- [x] Real render inside the container, `ffprobe`-verified.
- [x] Smoke script passes against the live stack.
- [x] `DEPLOYMENT_LXC.md` written.
- [x] `ROLLBACK.md` written with three levels.
- [ ] **Deployment on the operator's LXC** — blocked: host not accessible, not authorised.

## 5. Automation

- [x] Six n8n workflows generated, `active: false`.
- [x] All six import into real n8n 3.8.2.
- [x] A workflow executed end to end and queued a real job (HTTP 202).
- [x] Per-date idempotency verified: second run returned 200 with no duplicate.
- [x] `scripts/validate_workflows.py` guards against a literal bearer and a misplaced expression.
- [x] No token embedded in any workflow.
- [x] 14-tool MCP server; 22/22 integration checks.
- [x] MCP exposes no shell, filesystem or arbitrary-URL tool.
- [~] Schedule-triggered execution could not be started by the n8n CLI; payloads verified via a manual-trigger variant.

## 6. UI

- [x] Full single-page studio: dashboard, create, jobs, storyboard, assets, providers, automation, maintenance.
- [x] 34/34 browser checks at 1440×900 and 390×844.
- [x] Real render driven through the UI on both viewports.
- [x] Storyboard edit and approve through the UI.
- [x] No JavaScript errors.
- [x] Token held in page memory only.
- [x] Health tiles read the correct fields (`worker.healthy`, not `worker.alive`).

## 7. Capability honesty

- [x] The UI, API and docs state that native text-to-video is unavailable.
- [x] The capability registry returns `false` for image/audio/video on every model.
- [x] A capability only becomes `true` after a successful probe.
- [x] `mode: "harouter"` without a key returns `409`, not a silent demo fallback.
- [x] `/system/health` reports the three capability classes explicitly.

## 8. Documentation

- [x] `HAU_AI_VIDEO_STUDIO_REQUIREMENTS.md` — updated to v1.0.0-rc2 status.
- [x] `ARCHITECTURE.md`
- [x] `UPSTREAM_RESEARCH.md` — pinned revisions and open items.
- [x] `API_CONTRACT.md` — all 37 routes, including voice and native-video.
- [x] `DATABASE_SCHEMA.md` — tables, indexes, migrations.
- [x] `SECURITY_REVIEW.md` — S1 fixed, `pip-audit` result recorded.
- [x] `TEST_REPORT.md`
- [x] `VIDEO_QUALITY.md` — what the output looks like, including what does not work.
- [x] `PERFORMANCE_REPORT.md` — measured figures.
- [x] `DEPLOYMENT_LXC.md` — nine scripts documented.
- [x] `ROLLBACK.md`
- [x] `THIRD_PARTY.md` — including provenance for the six samples.
- [x] `README.md`
- [x] Six sample MP4s in `examples/`, each with storyboard, QC, `ffprobe`, subtitles and frames.
- [x] Seven template renders in `examples/templates/`.

## 9. Blocked, and why

| Item | Blocker | Who can clear it |
|---|---|---|
| Live HAROUTER calls (G3) | No runtime `HAROUTER_API_KEY`; paid calls not authorised | Operator supplies a key and authorises spend |
| LXC deployment (G8) | Host not accessible; deployment not authorised | Operator grants access and authorises deploy |
| LXC performance numbers | Host not accessible | Operator runs `scripts/benchmark.py` there |
| Neural voice (Piper) | Voice model not bundled; download not authorised | Operator supplies an ONNX voice model |
| Native generative video | No GPU host and no verified provider | Operator provisions a GPU host and verifies a provider |
| Pillow CVE-2026-137940 | No fixed upstream release exists | Upstream; `ImageMath` is unused here so exposure is low |

## 10. Before you call this production

1. Deploy to the LXC following `DEPLOYMENT_LXC.md` (`deploy.sh`, then `health-check.sh`, then `smoke.sh`).
2. Run `scripts/benchmark.py` on the real host and compare with `PERFORMANCE_REPORT.md`.
3. Make one small live HAROUTER job, then set `HAROUTER_DAILY_CALL_BUDGET`.
4. Enable n8n schedules only after reviewing each workflow's payload.
5. Rehearse `backup.sh` and `restore.sh` on the real host and confirm a restore returns the expected jobs.
6. Rotate the token if it was ever pasted anywhere outside `.env`.
7. Re-run `pip-audit -r requirements-mcp.txt` before any rebuild and upgrade Pillow when a fixed release ships.

Until steps 1–5 are done on your infrastructure, this is a **release candidate**,
not a certified production deployment.
