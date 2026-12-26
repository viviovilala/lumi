# Architecture

Hau AI Video Studio is a single-node, CPU-only, self-hosted video production
service. It turns a text brief into a rendered MP4 with burned-in captions and
optional local voice-over, entirely on the operator's own hardware.

This document describes the system as built for v1.0.0-rc2, including the
boundaries that exist on purpose.

---

## 1. What this system does and does not do

The product name says "AI Video Studio", so the capability boundary is stated
first, in the same terms the API and UI use.

| Category | Status | How it is produced |
|---|---|---|
| (A) AI-assisted motion graphics | **Available** | Procedural typographic cards drawn with Pillow, animated and encoded by FFmpeg. An LLM may write the copy; it never produces pixels. |
| (B) Licensed asset composition | **Available** | Operator-uploaded images/video composited with Ken Burns motion, scrims, card text and captions. |
| (C) Native generative video | **Unavailable** | No configured provider has demonstrated text-to-video. Nothing in the codebase can produce it. |

Category C is not "coming soon" or "experimental". The provider adapter has no
code path that requests video, image or audio generation, and the capability
registry reports `false` for all three until a probe proves otherwise. This is
enforced in `studio/providers/harouter.py` (`CAPABILITIES`) and surfaced
verbatim through `GET /api/v1/models` and the Providers screen.

---

## 2. Component map

```
                    ┌──────────────────────────────────────────┐
   operator ───────▶│  studio/api.py  (FastAPI, 127.0.0.1:8080) │
   browser          │  auth · rate limit · validation · routes │
                    └───────────────┬──────────────────────────┘
                                    │ enqueue (atomic INSERT)
                                    ▼
                    ┌──────────────────────────────────────────┐
                    │  SQLite (WAL)  data/jobs.sqlite3         │
                    │  jobs · storyboards · assets · events    │
                    │  audit · workers · provider_usage · meta │
                    └───────────────┬──────────────────────────┘
                                    │ atomic claim (lease)
                                    ▼
                    ┌──────────────────────────────────────────┐
   n8n / MCP ──────▶│  studio/worker.py  (separate process)    │
   (via REST)       │  studio/pipeline/run.py                  │
                    └───────────────┬──────────────────────────┘
                                    │
              ┌─────────────────────┼──────────────────────┐
              ▼                     ▼                      ▼
      providers/harouter      media/{assets,tts,          render.py
      chat only, optional     subtitles}                  FFmpeg + Pillow
              │                     │                      │
              └──────────► data/artifacts/<job>/<attempt>/ ◀┘
                           video.mp4 · plan.json · qc.json
                           manifest.json · captions.{srt,vtt,ass}
```

Three processes, one shared SQLite file and one shared data directory. There is
no message broker, no Redis, no Celery and no external database. That is a
deliberate choice for a single LXC container: SQLite in WAL mode handles the
write volume of a video queue comfortably, and it removes a whole class of
operational failure.

### Module responsibilities

| Module | Responsibility |
|---|---|
| `studio/config.py` | Every tunable, read from the environment. Clamps out-of-range values instead of trusting them. |
| `studio/schema.py` | Pydantic request/response models. Strict types, length limits, enum validation. |
| `studio/db.py` | Schema, additive migrations, atomic claim, lease/heartbeat, audit, purge. |
| `studio/api.py` | HTTP surface. Auth, idempotency, artifact serving, static UI mount. |
| `studio/worker.py` | Poll loop, lease renewal, stage execution, retry policy, graceful stop. |
| `studio/planner.py` | Brief → storyboard. Demo generator plus guarded LLM path. |
| `studio/pipeline/stages.py` | The stage table: key, label, progress band, timeout, retry policy. |
| `studio/pipeline/run.py` | Executes the stages, writes artifacts, assembles the manifest. |
| `studio/providers/harouter.py` | OpenAI-compatible chat adapter. Capability registry. Usage accounting. |
| `studio/media/assets.py` | Upload validation, magic-byte sniffing, SSRF guards, provenance. |
| `studio/media/tts.py` | Local TTS engines: piper, espeak-ng, Windows SAPI, macOS `say`. |
| `studio/media/subtitles.py` | Cue building, SRT/VTT/ASS serialisation, readability checks. |
| `studio/render.py` | Pillow card composition, FFmpeg filter graphs, QC via ffprobe. |
| `studio/errors.py` | Typed error codes shared by API, worker and pipeline. |

---

## 3. Request lifecycle

### 3.1 Enqueue

`POST /api/v1/jobs` validates the body against `JobRequest`, then inserts one row
with `status='queued'`.

Idempotency: when an `Idempotency-Key` header is present, `db.enqueue` performs
`INSERT ... ON CONFLICT(idem) DO NOTHING` and returns the existing row. The key
column is `UNIQUE`, so the database — not application logic — is the arbiter.
A replayed request returns `200` with the original job instead of creating a
second one.

Capacity: if the number of `queued` + `running` rows is at `MAX_PENDING_JOBS`,
the API returns `429` with `Retry-After`. This protects the worker from being
starved by a burst.

### 3.2 Claim

`db.claim` runs inside a single `BEGIN IMMEDIATE` transaction:

```sql
UPDATE jobs SET status='running', lease=?, attempt=attempt+1, stage='validate'
WHERE id = (SELECT id FROM jobs WHERE status='queued'
            ORDER BY created LIMIT 1)
RETURNING id, attempt;
```

Because the select and the update are in one immediate transaction, two workers
can never claim the same row. `attempt` increments atomically, which is what
makes per-attempt artifact directories safe.

A worker that dies holding a lease is recovered: `db.claim` also reclaims rows
whose `lease` has expired (`JOB_LEASE_SECONDS`), so a crash costs one lease
period, not a manual intervention.

### 3.3 Execute

The worker calls `pipeline.run.execute(job)` which walks the stage table. Each
stage reports progress into its band (e.g. render is 62→88), so a poller sees
monotonic progress rather than jumps.

Every stage writes its own artifacts into
`data/artifacts/<job_id>/attempt-<n>/`. A retry therefore never overwrites the
evidence from the failed attempt, which is essential for debugging a real render
failure.

Failure handling:

- Retryable stages (storyboard, voice) are re-run up to `max_attempts`.
- Non-retryable stages fail the job immediately with a typed error code.
- A retry creates a *new attempt*, never a new job, so the idempotency key and
  audit trail stay intact.

### 3.4 Finalise

`finalize` writes `manifest.json` (input echo, asset provenance, file hashes,
engine versions) and `qc.json`, then flips the job to `succeeded`. `latest`
points at the winning attempt.

---

## 4. The pipeline

| # | Stage | Progress | Timeout | Attempts | Retryable | Output |
|---|---|---|---|---|---|---|
| 1 | `validate` | 2–6 | 30 s | 1 | no | normalised request |
| 2 | `storyboard` | 6–22 | 330 s | 2 | yes | `plan.json` |
| 3 | `assets` | 22–30 | 120 s | 1 | no | normalised stills/clips |
| 4 | `voice` | 30–48 | 900 s | 2 | yes | narration WAV |
| 5 | `subtitles` | 48–54 | 60 s | 1 | no | cues, SRT/VTT/ASS |
| 6 | `compose` | 54–62 | 600 s | 1 | no | timeline |
| 7 | `render` | 62–88 | 600 s | 1 | no | `video.mp4` |
| 8 | `qc` | 88–95 | 120 s | 1 | no | `qc.json` |
| 9 | `finalize` | 95–100 | 60 s | 1 | no | `manifest.json` |
| 10 | `complete` | 100 | — | 1 | no | terminal state |

The stage table lives in `studio/pipeline/stages.py` and is exposed read-only at
`GET /api/v1/system/pipeline`, so the Health screen shows the real values rather
than a hand-maintained copy.

### Rendering approach

Cards are composed with Pillow at the target resolution, then encoded by
FFmpeg. Scene transitions use `xfade` where possible; if the filter graph fails,
the renderer falls back to plain concat rather than losing the render. This
fallback is why a supported-but-unusual codec combination degrades in quality
instead of failing the job.

Legibility is not left to the theme author. `ensure_legible()` in
`studio/render.py` computes WCAG relative luminance and contrast ratios for
every foreground/background pair and raises the foreground toward the
background until it clears a 4.5:1 floor. `GET /api/v1/config` returns the
post-adjustment palettes, so what the operator sees in the UI is what gets
rendered.

### Asset usage

`_scene_visuals` in `studio/pipeline/run.py` assigns operator-supplied stills to
card scenes in order. When fewer assets than scenes are supplied, the remaining
scenes fall back to procedural cards. Assets are never silently dropped.

---

## 5. Data model

Seven tables, all in one SQLite file. Full DDL, indexes and migration history
are in `docs/DATABASE_SCHEMA.md`.

Key invariants:

- `jobs.idem` is `UNIQUE` — idempotency is enforced by the database.
- `storyboards` is keyed by `(id, version)`. Editing a scene inserts a new
  version; nothing is updated in place, so an approved version can always be
  re-rendered exactly.
- `assets.sha256` is stored so provenance and deduplication are verifiable.
- `job_events` is append-only and keyed by `attempt`.
- `provider_usage` records every paid call for budget enforcement.

---

## 6. Provider boundary

HAROUTER is configured as `https://api.harouter.my.id/v1`, an OpenAI-compatible
endpoint. The adapter calls **only** `POST /chat/completions` and
`GET /models`.

- `CAPABILITIES` marks chat, JSON and vision as available and image, audio and
  video as `false`.
- `probe_capabilities()` exists so an operator can *prove* a capability claim
  before it is recorded. Nothing is asserted without a probe.
- `_guard_sources()` strips model-invented citations from the planner output.
  Only sources the operator supplied survive into the storyboard. This prevents
  a fabricated reference from reaching a published video.
- `HAROUTER_DAILY_CALL_BUDGET` is a hard ceiling on paid calls per UTC day.
- The HTTP client uses `trust_env=False`, so an ambient `HTTP_PROXY` cannot
  silently reroute provider traffic.

If `HAROUTER_API_KEY` is unset, `mode='demo'` still produces a complete video
using the deterministic storyboard generator. The product is fully functional
offline; the provider is an enhancement, not a dependency.

---

## 7. Authentication and authorization

Two bearer tokens, both read from the environment:

- `STUDIO_API_TOKEN` — operator. Full access.
- `STUDIO_READ_TOKEN` — optional reader. `GET` allowed, every write returns
  `403`.

Comparison is constant-time (`secrets.compare_digest`). `STUDIO_API_TOKEN` must
be at least 24 characters or the process refuses to start — a misconfigured
deployment fails loudly at boot rather than serving an empty token.

`STUDIO_ALLOW_UNAUTH_LOCAL` exists but defaults to `false`. It is a development
convenience, not a supported production mode.

The web UI never persists the token: it is held in a page variable and cleared
on disconnect. It is not written to `localStorage`, cookies or logs.

---

## 8. Network exposure

The default bind is `127.0.0.1`. In `compose.yaml` every published port is
`127.0.0.1:<port>`, so even a Docker deployment is unreachable from another
machine without an explicit SSH tunnel or reverse proxy.

Remote asset import is `ALLOW_REMOTE_ASSETS=false` by default. When enabled:

1. The host must match `ASSET_HOST_ALLOWLIST`.
2. Redirects are refused beyond `ASSET_MAX_REDIRECTS` (default 0).
3. Every resolved address is checked against loopback, private, link-local and
   cloud-metadata ranges before the connection is made.

Uploads are validated by content, not by filename: magic bytes are sniffed,
pixel counts and durations are bounded, and the stored name is a UUID. Nothing
is ever served from a client-supplied path — artifact routes accept a fixed enum
plus a UUID only.

---

## 9. Failure modes and their handling

| Failure | Behaviour |
|---|---|
| Worker crash mid-render | Lease expires, job is reclaimed, new attempt directory. |
| Provider timeout | Retried with backoff up to `HAROUTER_MAX_RETRIES`, then falls back to the demo storyboard. |
| FFmpeg `xfade` failure | Falls back to concat; the render still completes. |
| Disk full | Pre-flight storage check fails the job with a typed error before writing. |
| TTS engine missing | Falls through the engine chain; `voice='none'` is always valid. |
| Caption contrast too low | `ensure_legible()` raises the foreground contrast automatically. |
| Duplicate submission | `UNIQUE(idem)` returns the original job. |
| Queue saturated | `429` with `Retry-After`. |

---

## 10. Deliberate non-goals

- No distributed queue or horizontal scaling. One node, one worker by default.
- No user accounts or multi-tenancy. One operator, two tokens.
- No cloud TTS or cloud storage. Local engines and local disk only.
- No automatic publication to any platform. Delivery workflows surface
  approved, QC-passed jobs and stop there.
- No native generative video, and no claim of it.
