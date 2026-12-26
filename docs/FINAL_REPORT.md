# Hau AI Video Studio — Release Report

**Date:** 26 December 2026 (WIB)
**Artifact:** `Hau_AI_Video_Studio_v1.0-RC3.zip` (20.43 MB, 243 files)
**SHA-256:** published alongside the archive in
`Hau_AI_Video_Studio_v1.0-RC3.zip.sha256`. Verify with
`sha256sum -c Hau_AI_Video_Studio_v1.0-RC3.zip.sha256`. The digest is deliberately
not repeated inside the archive, because this file is itself part of the archive
and embedding the value would change the hash it states. (§12 records the
RC2 → RC3 delta; the application code is unchanged, so §1–§11 describe RC2 and
still apply.)
**Rollback baseline:** `_baseline/Hau_AI_Video_Studio_v1.0-RC.zip`,
SHA-256 `1be4e688d7c4cfb8516e8ffdbbdccc454d7b37daa7b50d5cef604cdf43dbea7a`
(verified unchanged).

**Verdict: RC3, not FINAL.** Every mandatory gate that could be run on this
host passes. Two are genuinely BLOCKED by things outside this environment:
live HAROUTER (no key, spend not authorised) and LXC deployment (host not
accessible, not authorised). Native generative video is not a mandatory gate; it
is unavailable by design (no GPU, no verified provider) and the adapter says so
honestly. A release cannot be called FINAL while a mandatory gate is BLOCKED, so
this is RC3 with a precise, honest list of what remains.

**Nothing was deployed, pushed or published.**

---

## 1. What changed from RC

| Area | RC | RC2 |
|---|---|---|
| Security | DNS rebinding open (S1) | **Fixed**, with regression tests |
| Dependencies | Never audited | `pip-audit` run; `mcp` 1.29.0 → 1.30.0 cleared 5 advisories |
| Templates | Themes only | **7 behavioural templates** (geometry, motion, grade, cards) |
| Samples | 1 silent demo | **6 real MP4s** + 7 template renders, all with sidecars |
| Voice | Render-only | Preview and estimate endpoints; robotic output disclosed via header |
| Native video | Not addressed | Adapter implemented, honestly reports `available: false` and returns `409` |
| Tests | 47 | **75** |
| LXC scripts | 3 | **9**, all syntax-checked |
| Docs | 12 | 13, including new `VIDEO_QUALITY.md` |
| Release archive | 64 files | 243 files |

---

## 2. Features

**Pipeline.** FastAPI + SQLite WAL + FFmpeg, unchanged architecturally. A job is
planned into a versioned storyboard, edited, approved, then rendered by a worker
that claims it atomically.

**Seven templates.** Educational explainer, documentary, faceless short, tech
news, product showcase, data visualisation, cinematic. A template is behaviour:
layout geometry, Ken Burns motion, colour grade, letterboxing, intro/outro cards,
lower thirds, a real bar chart from `Scene.data`, and a default aspect, theme and
transition. All seven render a real MP4 and pass QC.

**Voice.** piper / espeak-ng / SAPI / `say`, selected automatically, all local.
`POST /api/v1/voice/preview` returns WAV with `X-Voice-Engine`,
`X-Voice-Duration` and `X-Voice-Robotic` so the UI can warn honestly.

**Subtitles.** SRT, VTT and burned ASS that now agree line for line
(`WrapStyle: 2` makes our breaks authoritative), with balanced two-line
wrapping and a computed bottom margin that clears both the progress rail and
any lower third.

**Assets.** Upload-only by default, with a mandatory licence declaration and
recorded SHA-256, dimensions and provenance.

**Automation.** Six n8n workflows (inactive) and a 14-tool MCP server, both
ordinary authenticated API clients that cannot bypass queue validation.

**Operations.** Nine LXC lifecycle scripts, and a QC report on every render.

---

## 3. Sample media (all rendered inside the release container)

| File | Template | Frame | Length | Loudness | QC |
|---|---|---|---|---|---|
| `educational-id.mp4` | Educational explainer | 720×1280 | 19.05 s | −17.3 LUFS | 12/12 |
| `educational-en.mp4` | Educational explainer | 1920×1080 | 18.05 s | −17.0 LUFS | 12/12 |
| `faceless-short.mp4` | Faceless short | 720×1280 | 18.04 s | −16.9 LUFS | 12/12 |
| `product-showcase.mp4` | Product showcase | 720×1280 | 18.05 s | −17.2 LUFS | 12/12 |
| `motion-graphics.mp4` | Data visualisation | 1920×1080 | 18.05 s | −17.1 LUFS | 12/12 |
| `landscape-1080p.mp4` | Cinematic | 1920×1080 | 22.87 s | −17.6 LUFS | 12/12 |

Every sample has a `.storyboard.json`, `.qc.json`, `.ffprobe.json`,
`.manifest.json` (with asset provenance), `.srt`, `.vtt` and `.ass`, plus five
extracted frames under `examples/frames/`. `examples/samples.json` indexes them
and names the exact image.

**Quality, stated plainly.** These are competent motion graphics with a robotic
narrator. The typography is real layout logic, motion is restrained, and the
cinematic template looks intentional. But the voice is unmistakably synthetic,
there is no word-level subtitle timing, illustrations are geometric stand-ins,
and there is no music. `docs/VIDEO_QUALITY.md` says all of this at length.

---

## 4. Security

| ID | Finding | Status |
|---|---|---|
| S1 | DNS rebinding on remote asset import | **Fixed** — resolve once, require every answer to be public, pin the connection to the validated IP, re-validate each redirect |
| S2 | `STUDIO_ALLOW_UNAUTH_LOCAL` grants operator scope | Documented, unused |
| S3 | Shared token blurs automation identity | Accepted |
| S4 | No HSTS (proxy's job) | Accepted |
| S5 | Upload parsing relies on Pillow/FFmpeg | Accepted, pinned |
| S6 | Audit log mutable on disk | Accepted |
| S7 | No dependency scanning | **Addressed** — `pip-audit` per release |
| S8 | Pillow 13.0.0 CVE-2026-137940 | Accepted — no fix exists; `ImageMath` unused here |

`pip-audit` now reports exactly one finding: the Pillow advisory. No high or
critical findings. Remote import remains off by default.

---

## 5. Bugs found by testing, not by inspection

Every one of these passed technical QC or looked fine in review. They were
found by running the thing.

| Defect | Symptom | Fix |
|---|---|---|
| `restore.sh` reported success after failing | `/data` is a volume mount point, so `mv /data` was denied; `sh -c` swallowed it and the script printed "previous data kept" while nothing moved | Move volume *contents* into `/data/.pre-restore-<stamp>` under `set -e` |
| Integrity check silently skipped | No host `sqlite3`, so backup said "check skipped" and restore had no verification | Verify inside the container; fail if not `ok` |
| Fresh worker invisible | Registered only on first claim or after 60 s, so post-deploy health failed against a healthy stack | Register at startup, beat on `WORKER_HEARTBEAT_SECONDS`; regression test |
| Short narration at −52 LUFS | Single-pass `loudnorm` attenuated short high-crest clips | Pad before measuring, trim after |
| ASS re-wrapped cues | Burned subtitle showed 3 lines while SRT/VTT said 2 | `WrapStyle: 2` |
| `both`-mode collision | Caption panel and burned subtitle occupied the same band | `reserve_bottom` |
| Topic spliced into a verb | "Meet Introducing the Atlas mechanical keyboard" | Topic may only appear as a standalone label |
| Grain crushed frames | Letterboxed templates failed `black_frames` | Per-pixel clamping |

---

## 6. Gate matrix

| Gate | Check | Result |
|---|---|---|
| G0 | compile, JS syntax, shell syntax, workflows, compose, secret scan | **PASS** — 21 modules, `node --check`, 9/9 scripts, 6/6 workflows, both compose files |
| G1 | unit + integration suite | **PASS** — 75/75 |
| G2 | Docker build, compose start, health, smoke, real render | **PASS** — from the extracted archive |
| G3 | live HAROUTER | **BLOCKED** — no key; spend not authorised |
| G4 | TTS ID + EN, loudness, A/V sync | **PASS** — 6/6 samples in container |
| G5 | n8n + MCP | **PASS** — 6 workflows, MCP 22/22 |
| G6 | browser E2E desktop + mobile | **PASS** — 34/34 |
| G7 | backup/restore, security review, dependency audit | **PASS** — drilled end to end; `pip-audit` run |
| G8 | LXC deployment | **BLOCKED** — host inaccessible, deploy unauthorised |

---

## 7. Archive verification

The released ZIP was extracted to a clean directory and re-verified there:

- 243 files; no `.env`, `data/`, `_baseline`, `docs/e2e`, `__pycache__` or `.pyc`.
- 75/75 tests pass; 6/6 workflows valid.
- `docker build` succeeds; the image imports `studio.api`, reports
  `1.0.0-rc2`, ships ffmpeg/ffprobe/espeak-ng/sqlite3, and runs as uid 10001.
- Stack starts healthy; worker registered within 8 s; smoke test renders a real
  12.03 s MP4 passing 12/12 QC.
- Backup → diverge → restore returns exactly the backed-up job, and the restored
  MP4 downloads and probes as H.264 720×1280 + AAC.

---

## 8. LXC deployment (procedure verified, deployment not performed)

```bash
scp Hau_AI_Video_Studio_v1.0-RC3.zip Hau_AI_Video_Studio_v1.0-RC3.zip.sha256 USER@LXC_IP:/opt/
ssh USER@LXC_IP
cd /opt && sha256sum -c Hau_AI_Video_Studio_v1.0-RC3.zip.sha256
unzip Hau_AI_Video_Studio_v1.0-RC3.zip && cd hau-ai-video-studio
bash scripts/init-env.sh
bash scripts/preflight.sh
bash scripts/deploy.sh
bash scripts/health-check.sh
bash scripts/smoke.sh
```

Reach it from a workstation through a tunnel, never by exposing the port:

```bash
ssh -N -L 8080:127.0.0.1:8080 USER@LXC_IP
```

Requirements: Debian 12 LXC with `features: nesting=1`, ≥ 2 vCPU, ≥ 2 GB RAM,
≥ 10 GB disk, Docker 24+ with Compose v2. **Do not run the LXC privileged.**
Every published port is `127.0.0.1` only, enforced by `compose.yaml` and
re-checked by `deploy.sh`.

| Script | Purpose |
|---|---|
| `preflight.sh` | Docker/Compose/`.env` checks, resource report |
| `init-env.sh` | Generates `.env` (`0600`), refuses to overwrite |
| `deploy.sh` | Validates permissions/binding, builds, starts, waits for health |
| `health-check.sh` | Asserts live worker, ffmpeg/ffprobe, storage headroom |
| `smoke.sh` | Renders a real job and verifies the MP4 |
| `backup.sh` | Stops worker, online backup, verifies, archives, restarts worker |
| `restore.sh` | Stops writers, moves data aside, restores, verifies |
| `update.sh` | Backs up, stops writers, archives tree, applies new release |
| `rollback.sh` | Swaps a previous tree back, rebuilds, restarts |

**Backup/rollback.** Back up with `bash scripts/backup.sh` (default
`/var/backups/hau-studio`). Restore with
`HAU_RESTORE_CONFIRM=yes bash scripts/restore.sh <archive>`; current data is
moved to `/data/.pre-restore-<stamp>` and never deleted. Roll a release back
with `bash scripts/rollback.sh <previous-tree>`; the database is not rolled back
because schema changes are additive.

---

## 9. HAROUTER

**BLOCKED, and unchanged in capability.** There is no `HAROUTER_API_KEY` in the
runtime environment, and paid calls were not authorised, so no live inference,
latency, token or cost figure is claimed. The request builder, redaction and
error classification are covered by unit tests against a mock transport, and
demo mode makes zero network calls.

The capability registry keeps `image`, `audio` and `video` at `false` for every
model. **HAROUTER is used only for storyboard text via chat/completions. It is
not claimed to generate video.**

To clear this gate: supply a key through `.env` (never a tracked file or a
pasted prompt) and authorise a bounded spend.

---

## 10. Known limitations

- **Robotic voice.** eSpeak NG only; Piper needs an ONNX model you supply.
- **No word-level timing.** Cues come from measured scene duration.
- **No real footage.** Without uploads every scene is a generated card.
- **No music or sound design.**
- **Illustrative data.** Charts are labelled as illustrative; the planner never
  invents statistics.
- **Pillow advisory.** CVE-2026-137940 has no fix; the affected path is unused.
- **No LXC numbers.** Performance was measured on a Docker host.
- **Native video unavailable.** Adapter present, blocked by design.

---

## 11. Verdict

**RC3.** The artifact is internally consistent, fully tested on this host, and
verified from its own archive. What remains is not unfinished work: it is two
gates that require the operator's infrastructure or authorisation. Cleared, in
order of value:

1. **HAROUTER key + bounded budget** — unlocks live storyboard generation (G3).
2. **LXC access + deploy authorisation** — unlocks G8 and real performance numbers.
3. **Piper ONNX voice** — the single largest quality jump available.

None of these change the architecture. None are hidden behind a fake preview:
every control does something real, and every unavailable capability says so.

---

## 12. Freeze review — RC2 → RC3

RC2 was frozen and re-audited against its own archive before handoff. The tree
was confirmed byte-identical to the RC2 archive (243/243 files, no drift), so the
browser and MCP results still hold. Three defects were found and fixed during
that review; nothing else was touched.

| Fix | Why it mattered |
|---|---|
| This document and `RELEASE_READINESS.md` claimed 242 files (three occurrences) | The archive contains 243. Corrected, so the number an operator checks matches the artifact. |
| `update.sh` / `rollback.sh` did not copy `.dockerignore` | An installation created from RC1 has no `.dockerignore`, so a later update left it absent and the build context began including `.env` and `data/` — the exact files the archive deliberately excludes. Reproduced, then fixed by adding `.dockerignore` and `.env.example` to the copy list. `.env` itself is still never copied. |
| `SECURITY_REVIEW.md` §14 justified the Pillow advisory by "`ImageMath` is unused" | Replaced with a reachability analysis across all three required conditions, plus the residual risks that remain. The conclusion is unchanged (low), but it is now supported by evidence. |

Verified after the change: 75/75 tests, 6/6 workflows, 9/9 scripts pass
`bash -n`, and the copy-loop fix was exercised on a synthetic tree (stale
`.dockerignore` refreshed, operator `.env` preserved).
