# Test Report

**Release:** v1.0.0-rc2 · **Date:** 26 December 2026 (WIB)
**Scope:** the release artifact at `C:\laragon\www\hau-ai-video-studio`.
**Environment:** Windows 11 host (8 logical CPUs, 16 GB) running Python 3.12.10
for the unit suite, and Docker Desktop for the container stack. All shipped
media was rendered **inside the release container**
(`hau-video-studio:1.0-rc2`, FFmpeg 5.1.9-0+deb12u1), not on the host.

**Result legend**

- **PASS** — the check ran on this artifact and succeeded.
- **FAIL** — the check ran and failed. (No gate is FAIL.)
- **BLOCKED** — the check could not run; the reason is stated.
- **NOT RUN** — the check is out of scope for this release.

Nothing below is asserted without evidence. Where a claim is limited, the
limitation is written next to it.

---

## 1. Summary

| Gate | Check | Result | Evidence |
|---|---|---|---|
| G0 | Static: compile, JS syntax, shell syntax, workflow JSON, compose YAML, secret scan | **PASS** | 21 modules import; `node --check`; 9/9 shell scripts parse; 6/6 workflows validated; both compose files parse |
| G1 | Unit + integration suite | **PASS** | **75/75 tests**, 64 s |
| G2 | Docker build, compose start, health, smoke, real render | **PASS** | Image built; api+worker healthy; smoke passed; ffprobe verified |
| G3 | Live HAROUTER calls | **BLOCKED** | No runtime `HAROUTER_API_KEY`; paid calls not authorised |
| G4 | TTS ID + EN, audio duration, loudness, A/V sync | **PASS** | 6/6 samples in container; −16.9…−17.6 LUFS; A/V sync within tolerance |
| G5 | n8n import + execution; MCP integration | **PASS** | 6 workflows revalidated; MCP **22/22** |
| G6 | Browser E2E, desktop + mobile | **PASS** | **34/34** at 1440×900 and 390×844 |
| G7 | Backup/restore, security review, dependency audit | **PASS** | Restore drilled, 19 jobs preserved; `pip-audit` run (1 accepted Pillow advisory) |
| G8 | Deployment on the operator's LXC | **BLOCKED** | Host not accessible; deployment not authorised |

**Totals measured on this artifact:** 75 unit tests, 34 browser checks, 22 MCP
checks, 6 n8n workflows revalidated, **6/6 shipped samples + 7/7 templates
rendered inside the container and `ffprobe`-verified**, 5 frames per sample
inspected by eye.

### What changed from RC1

RC1 reported 47 unit tests, 4 renders and no dependency audit. RC2 adds 28
tests, ships six real samples with sidecars, renders all seven templates, fixes
a DNS-rebinding finding, and runs `pip-audit`. The defects those additions
surfaced are listed in §7.

---

## 2. G1 — Unit and integration suite

```
python -m unittest discover -s tests
Ran 75 tests in 64.104s
OK
```

The suite runs against a temporary data directory (it patches both `db.DATA`
and `config.DATA`), so it never touches real data. Provider calls use an
injected `httpx.MockTransport`, so no network request leaves the machine.

### What the 75 tests cover

| Area | Representative tests |
|---|---|
| Auth | `test_api_requires_bearer`, `test_read_token_is_read_only`, `test_security_headers_present` |
| Limits | `test_oversized_body_rejected`, `test_queue_limit`, `test_rate_limit_retryable` |
| Validation | `test_invalid_requests`, `test_extra_fields_rejected`, `test_topic_is_sanitised` |
| Idempotency | `test_same_key_returns_same_job`, `test_different_keys_create_different_jobs` |
| Queue integrity | `test_lease_expiry_and_attempt_isolation`, `test_stale_worker_rows_are_pruned` |
| Lifecycle | `test_cancel_queued_job`, `test_cancel_running_job_is_flagged`, `test_retry_requires_failed` |
| Planner | `test_demo_storyboard_is_deterministic`, `test_strict_json_extraction`, `test_invented_sources_are_stripped`, `test_demo_topics_are_never_spliced_into_a_verb_phrase` |
| Provider | `test_harouter_contract`, `test_provider_body_is_redacted`, `test_auth_error_not_retried`, `test_timeout_classified`, `test_bad_payload_classified` |
| Capability honesty | `test_capability_registry_never_claims_video` |
| Storyboards | `test_storyboard_api_lifecycle` |
| Assets / SSRF | `test_upload_requires_license`, `test_disguised_executable_rejected`, `test_path_traversal_filename_is_neutralised`, `test_asset_path_escape_refused`, `test_remote_import_disabled_by_default`, plus `SsrfHardeningTests` (private IP, hostname resolving private, IPv4-mapped loopback, metadata endpoint, off-allowlist, pinning) |
| Render (real FFmpeg) | `test_portrait_720p_render`, `test_landscape_1080p_render`, `test_captions_are_emitted`, `test_artifact_listing`, `test_render_before_completion_conflicts` |
| Subtitles | `test_cues_cover_the_timeline`, `test_srt_and_vtt_formatting`, `test_ass_wraps_exactly_like_srt_and_vtt` |
| Templates | `test_every_template_renders_a_real_mp4`, `test_templates_are_structurally_different`, `test_dataviz_template_draws_bars_from_scene_data`, `test_letterbox_adds_bars_without_cropping`, `test_vignette_keeps_the_centre_untouched`, `test_grain_does_not_crush_the_image`, `test_burned_captions_do_not_double_print_the_body`, `test_cinematic_template_adds_intro_and_outro` |
| Native video (honest BLOCKED) | `test_native_video_is_blocked_and_honest`, `test_native_video_submission_is_refused`, `test_gpu_detection_never_raises` |
| Voice preview | `test_estimate_is_available`, `test_preview_returns_wav_when_an_engine_exists`, `test_read_token_cannot_request_preview`, `test_unknown_engine_reports_conflict` |
| Artifact portability | `test_artifact_resolution_uses_the_db_attempt_not_a_symlink`, `test_retry_keeps_previous_attempt_directory` |
| Loudness | `test_high_crest_narration_is_normalised_not_attenuated` |

### Tests added during the release

Each of these failed before its fix. Where practical the failure was confirmed
by temporarily reverting the fix.

- `test_stale_worker_rows_are_pruned` — a recreated container left a ghost
  worker row that inflated the count forever.
- `test_high_crest_narration_is_normalised_not_attenuated` — short, high-crest
  narration was *attenuated* to ≈−53 LUFS by single-pass `loudnorm`. The test
  synthesises a pulse train plus a bed and asserts the result lands near −17
  LUFS; the old chain produces −33.9, the new chain −18.6.
- `test_both_mode_keeps_caption_panel_above_burned_subtitles` — in `both` mode
  the card panel and the burned subtitle band occupied the same pixels. The
  test asserts panel bottom < band start (969 < 1008).
- `test_demo_topics_are_never_spliced_into_a_verb_phrase` — the demo planner
  produced "Meet Introducing the Atlas mechanical keyboard".
- `test_ass_wraps_exactly_like_srt_and_vtt` — ASS re-wrapped a two-line cue into
  three lines, so the burned subtitle disagreed with the SRT/VTT sidecars.
- `test_worker_registers_before_claiming_any_job` — a freshly started worker was
  invisible to `/system/health` for up to 60 s, so a post-deploy health check
  failed against a perfectly healthy stack.
- `SsrfHardeningTests` — DNS rebinding (see §6).

---

## 3. G2 — Docker stack

### Build

```
docker build -t hau-video-studio:1.0-rc2 .
sha256:82ad35781141dc1b5af72407246b81e62ba22ce0e2e6ede393f55daf3ee1e560
```

Base image `python:3.12.10-slim-bookworm`. Runtime packages: `ffmpeg`,
`espeak-ng`, `fonts-dejavu-core`, `tini`, `sqlite3`. Runs as uid 10001.

### Compose validation

| File set | Outcome |
|---|---|
| `compose.yaml` alone | **PASS** — resolves with only `STUDIO_API_TOKEN`; n8n key not required |
| `compose.yaml` + `compose.automation.yaml` | **PASS** — requires `N8N_ENCRYPTION_KEY`, as intended |
| All published ports | `127.0.0.1:<port>` — verified with `docker compose config` |

### Real render inside the container

Six samples rendered from the release image (`scripts/samples.py`). Every file
is H.264 High / `yuv420p` / 24 fps with AAC 48 kHz mono and `+faststart`.

| Sample | Template | Frame | Duration | Size | Loudness | QC |
|---|---|---|---|---|---|---|
| `educational-id` | Educational explainer | 720×1280 | 19.05 s | 452 076 B | −17.3 LUFS | 12/12 |
| `educational-en` | Educational explainer | 1920×1080 | 18.05 s | 590 208 B | −17.0 LUFS | 12/12 |
| `faceless-short` | Faceless short | 720×1280 | 18.04 s | 249 320 B | −16.9 LUFS | 12/12 |
| `product-showcase` | Product showcase | 720×1280 | 18.05 s | 439 045 B | −17.2 LUFS | 12/12 |
| `motion-graphics` | Data visualisation | 1920×1080 | 18.05 s | 327 974 B | −17.1 LUFS | 12/12 |
| `landscape-1080p` | Cinematic | 1920×1080 | 22.87 s | 1 901 752 B | −17.6 LUFS | 12/12 |

The twelve QC checks are `has_video`, `has_audio`, `h264`, `aac`, `dimensions`,
`duration`, `fps`, `pix_fmt`, `non_empty`, `av_sync`, `black_frames`,
`loudness`.

Five frames were extracted from each sample and inspected by eye. Visual
quality is assessed separately in `docs/VIDEO_QUALITY.md`; passing QC is not
evidence of cinematic quality.

### Templates

```
7/7 templates rendered
```

`scripts/render_templates.py` renders all seven templates
(`explainer`, `documentary`, `faceless`, `technews`, `showcase`, `dataviz`,
`cinematic`) inside the container, each with a QC report and four extracted
frames under `examples/templates/`.

### Smoke script

`scripts/smoke.py` enqueues a job, waits for the worker, and asserts the QC
report passed and the dimensions match. It is run by `scripts/smoke.sh` after
`scripts/init-env.sh` on the target host.

---

## 4. G4 — Voice

| Language | Engine | Loudness | QC |
|---|---|---|---|
| Indonesian (`educational-id`) | eSpeak NG | −17.3 LUFS | 12/12 |
| English (`educational-en`) | eSpeak NG | −17.0 LUFS | 12/12 |
| English (`faceless-short`) | eSpeak NG | −16.9 LUFS | 12/12 |

A/V sync is a QC check (`av_sync`) and passes for every sample. The audio
duration tracks the measured narration per scene rather than a fixed estimate.

**Disclosed limitation.** eSpeak NG is intelligible but unmistakably robotic.
There is no word-level subtitle timing: cues derive from measured scene
duration and split on sentence boundaries, so they are not forced-aligned to
phonemes. Both facts are stated in the API (`voice_note`), the UI, and
`docs/VIDEO_QUALITY.md`. Neural voices (Piper) are not installed; downloading
models was not authorised.

---

## 5. G5 — Automation and MCP

### n8n workflows

```
[PASS] n8n-job-monitor.json (5 nodes, active=False)
[PASS] n8n-manual-video.json (2 nodes, active=False)
6/6 workflows valid
```

The workflows were imported into a live n8n 3.8.2 during the release and
executed end to end (job queued, rendered, replayed with the same idempotency
key returning `200`). They ship **inactive** and must be reviewed before
activation.

### MCP

```
22/22 passed
```

`scripts/test_mcp.py` drives the stdio MCP server as a real client: 14 tools,
no shell/exec tool exposed, capability registry never claims native video,
storyboard lifecycle, idempotent job creation through the agent path, render
completion, and QC inspection. Every tool call goes through the authenticated
REST API, so no path bypasses the queue.

---

## 6. G7 — Security and dependencies

`SECURITY_REVIEW.md` documents the threat model and findings.

### SSRF / DNS rebinding (S1) — fixed

`resolve_public()` resolves the hostname **once**, requires every returned
address to be globally routable, and the caller connects to the pinned IP while
preserving SNI and the original `Host` header. Redirects are re-validated per
hop and refused entirely when `ASSET_MAX_REDIRECTS` is 0. Remote import stays
off by default.

### `pip-audit`

```
pip-audit -r requirements-mcp.txt
Found 1 known vulnerability in 1 package
Name   Version ID              Fix Versions
pillow 13.0.0  CVE-2026-137940
```

- `mcp` was bumped **1.29.0 → 1.30.0**, clearing five advisories.
- The remaining finding is **Pillow 13.0.0 CVE-2026-137940**. No fixed release
  exists. The affected path is `ImageMath`, which this project does not import
  (`grep -r ImageMath studio/` returns nothing). Recorded as an accepted
  low-risk finding, not silently ignored.

### Backup / restore

Drilled end to end against the extracted release archive running as a real
compose stack (`scripts/backup.sh` then `scripts/restore.sh`):

1. `backup.sh` stopped the worker, took a snapshot with sqlite3's online backup
   API, verified `PRAGMA integrity_check` **inside the container**, archived the
   database with `assets/` and `artifacts/`, and restarted the worker.
2. A second job was submitted so the live database diverged from the backup.
3. `restore.sh` stopped api and worker, moved the current data aside, wrote the
   backup back, verified it, and restarted the stack.
4. The restored instance held exactly the backed-up job; the diverging job was
   gone; the restored `video.mp4` downloaded and `ffprobe`-confirmed as
   H.264 720×1280 + AAC, 12.03 s.

Two real defects were found by running this drill rather than describing it:

| Defect | Symptom | Fix |
|---|---|---|
| `restore.sh` reported success after failing to move the data | `/data` is a volume mount point, so `mv /data ...` failed with permission denied; `sh -c` swallowed the error and the script printed "previous data kept" while nothing had been moved | Move the volume *contents* into `/data/.pre-restore-<stamp>` under `set -e`, so a failure aborts |
| Integrity check silently skipped | The host has no `sqlite3`, so the backup printed "integrity check skipped" and the restore had no verification at all | Verify inside the container, where `sqlite3` is guaranteed, and fail if it is not `ok` |

A third, in the worker, was found while checking the stack after deploy:

| Defect | Symptom | Fix |
|---|---|---|
| Fresh worker invisible to health | The worker registered only on its first job claim or after 30 idle polls (60 s), so a post-deploy health check saw `alive: 0` | Register at startup and beat on `WORKER_HEARTBEAT_SECONDS`; regression test `test_worker_registers_before_claiming_any_job` |

### Secrets

`scripts/deploy.sh` refuses a `.env` that is group/world readable, refuses a
token under 24 characters, and refuses to deploy if `compose.yaml` no longer
binds the API to `127.0.0.1`. No secret appears in any tracked file, log or
artifact.

---

## 7. G0 — Static and shell

| Check | Result |
|---|---|
| `python -m compileall studio` | PASS |
| `node --check studio/static/app.js` | PASS |
| `bash -n` on all 9 scripts (`preflight`, `init-env`, `deploy`, `update`, `health-check`, `smoke`, `backup`, `restore`, `rollback`) | PASS |
| 6 n8n workflow JSON files | PASS (validated by `scripts/validate_workflows.py`) |
| Both compose files | PASS |
| Secret scan of tracked files | PASS |
| 6 samples: `ffprobe` + QC + sidecars | PASS |

The shell scripts were **syntax-checked only**. They were not executed: `deploy.sh`,
`update.sh`, `restore.sh` and `rollback.sh` mutate a real installation, and no LXC
host was available or authorised.

---

## 8. G3 — HAROUTER (BLOCKED)

**BLOCKED.** No `HAROUTER_API_KEY` exists in the runtime environment, and paid
calls were not authorised. The adapter, request builder, redaction and error
classification are covered by unit tests against a mock transport, and demo mode
makes zero network calls. No latency, token or cost figure is claimed for a
live model, and it is **not** claimed that HAROUTER generates video — the
capability registry keeps `video: false`.

---

## 9. G8 — LXC (BLOCKED)

**BLOCKED.** The operator's LXC host was not accessible and deployment was not
authorised. `docs/DEPLOYMENT_LXC.md` describes a procedure validated against the
artifact (both compose files parse, image builds, stack runs on a Docker host),
and the nine scripts are syntax-checked, but no command was run on the target.
No deployment is claimed.

---

## 10. Not run

| Item | Reason |
|---|---|
| Live HAROUTER inference | No key; paid calls unauthorised (G3) |
| LXC deployment | Host unavailable; deploy unauthorised (G8) |
| Piper / neural voice | Models absent; download unauthorised |
| Native generative video | No GPU host and no verified provider; adapter reports `available: False` |
| Licensed stock provider | No provider decision or credentials; adapter disabled by default |
| Sustained load / soak test | Out of scope; `docs/PERFORMANCE_REPORT.md` covers single-node throughput |
