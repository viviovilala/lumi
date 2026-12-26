# API Contract

Base URL (default): `http://127.0.0.1:8080`

All endpoints are JSON unless noted. The interactive OpenAPI document is served
at `/docs` and the raw schema at `/openapi.json`.

---

## 1. Authentication

Every `/api/v1/*` endpoint requires a bearer token:

```http
Authorization: Bearer <STUDIO_API_TOKEN>
```

| Token | Scope | Writes |
|---|---|---|
| `STUDIO_API_TOKEN` | operator | allowed |
| `STUDIO_READ_TOKEN` (optional) | reader | `403 forbidden` |

- Tokens are compared in constant time (`hmac.compare_digest`).
- `STUDIO_API_TOKEN` must be ≥ 24 characters; the process refuses to start
  otherwise.
- Missing or wrong token → `401` with `WWW-Authenticate: Bearer`.
- Valid reader token on a write → `403` with `code: "forbidden"`.

`GET /health` is the only unauthenticated endpoint. It reports liveness only and
never exposes configuration.

### Error envelope

Errors raised by studio code use a flat object:

```json
{
  "detail": "Scenes must be between 2 and 6",
  "code": "validation_error",
  "retryable": false
}
```

`code` and `retryable` are always present on studio errors. FastAPI's own
request-validation errors (`422` from the framework) use its standard `detail`
array instead, and carry no `code`:

```json
{"detail": [{"type": "string_too_short", "loc": ["body", "topic"],
             "msg": "String should have at least 3 characters", "input": "x",
             "ctx": {"min_length": 3}}]}
```

| HTTP | `code` | Meaning |
|---|---|---|
| 400 | `bad_request` | Malformed request |
| 401 | `unauthorized` | Missing or invalid token |
| 403 | `forbidden` | Reader token used for a write |
| 404 | `not_found` | Unknown id or artifact |
| 409 | `conflict` | State conflict (unapproved storyboard, idempotency mismatch) |
| 409 | `capability_unavailable` | Requested capability has no verified provider |
| 413 | `payload_too_large` | Body exceeds `MAX_REQUEST_BYTES` or the upload limit |
| 422 | `validation_error` | Field validation failed |
| 422 | `media_invalid` | Upload failed content validation |
| 429 | `rate_limited` | Per-minute rate limit exceeded |
| 429 | `quota_exceeded` | Queue full, storage full, or daily budget hit |
| 502 | `provider_error` | Upstream provider failure |
| 504 | `stage_timeout` | A pipeline stage exceeded its timeout |

`Retry-After` is set on `429` responses.

### Rate limiting

`RATE_LIMIT_PER_MINUTE` (default 120) is applied per client. Exceeding it
returns `429` with `Retry-After: 60`.

---

## 2. Jobs

### `POST /api/v1/jobs`

Queue a render. Returns `202` for a new job and `200` when the
`Idempotency-Key` replays an existing job.

Headers:

| Header | Required | Notes |
|---|---|---|
| `Idempotency-Key` | no | ≤ 128 chars. Unique. Reuse with a different body → `409`. |

Request body (`JobRequest`):

| Field | Type | Default | Notes |
|---|---|---|---|
| `topic` | string | — | Required. 3–500 chars. |
| `language` | `"id"` \| `"en"` | `"id"` | |
| `mode` | `"demo"` \| `"harouter"` | `"demo"` | `harouter` requires `HAROUTER_API_KEY`, else `409`. |
| `model` | string | allowlist default | Must be in `HAROUTER_ALLOWED_MODELS`. |
| `aspect` | `"9:16"` \| `"16:9"` \| `"1:1"` | `"9:16"` | |
| `resolution` | `"720p"` \| `"1080p"` | `"720p"` | |
| `scenes` | int | `3` | 2–`MAX_SCENES` (default 6). |
| `voice` | `"none"` \| `"espeak"` \| `"auto"` | `"none"` | `auto` picks the best installed local engine. |
| `voice_id` | string | `""` | Engine-specific voice selection. |
| `theme` | `"ink"` \| `"ocean"` \| `"ember"` \| `"sand"` \| `"graphite"` | `"ink"` | |
| `transition` | `"cut"` \| `"crossfade"` \| `"fade"` \| `"slide"` \| null | `null` | `null` uses the server default. |
| `captions` | `"card"` \| `"burn"` \| `"both"` \| `"none"` \| null | `null` | `null` uses the server default (`burn`). |
| `tone` | `"neutral"` \| `"energetic"` \| `"calm"` \| `"professional"` | `"neutral"` | |
| `audience` | string | `""` | ≤ 200 chars. |
| `objective` | string | `""` | ≤ 300 chars. |
| `storyboard_id` | uuid \| null | `null` | Must reference an **approved** storyboard, else `409`. |
| `storyboard_version` | int \| null | `null` | `null` uses the approved version. |
| `asset_ids` | uuid[] | `[]` | Every id must exist, else `422`. |
| `sources` | Source[] | `[]` | Operator-supplied citations only. |
| `seed` | int \| null | `null` | Determinism for demo storyboards. |

Response (`201`→never; `202` or `200`):

```json
{
  "id": "b1f0…",
  "status": "queued",
  "progress": 0,
  "stage": "queued",
  "attempt": 0,
  "request": { "topic": "…", "scenes": 3, "…": "…" },
  "result": null,
  "error": null,
  "error_code": null,
  "created": 1798221230.31,
  "updated": 1798221230.31,
  "started": null,
  "finished": null,
  "storyboard_id": null,
  "storyboard_version": null
}
```

Semantics:

- **Idempotent.** The same key and same normalised body returns the original
  job with `200`. The same key and a different body returns `409`.
- **Atomic enqueue.** Enforced by `UNIQUE(idem)` plus a transaction.
- **Capacity.** When `queued + running >= MAX_PENDING_JOBS` → `429 quota_exceeded`.
- **Storage.** When used storage exceeds `STORAGE_LIMIT_MB` → `429 quota_exceeded`.

### `GET /api/v1/jobs`

Query: `limit` (1–100, default 20), `offset` (≥0), `status`
(`queued|running|succeeded|failed|cancelled`).

```json
{
  "jobs": [ { "id": "…", "status": "succeeded", "…": "…" } ],
  "counts": { "queued": 0, "running": 0, "succeeded": 4, "failed": 0, "cancelled": 0 }
}
```

### `GET /api/v1/jobs/{job_id}`

Returns the job plus `events`: an append-only trail of
`{stage, status, code, detail, created, attempt}`.

### `POST /api/v1/jobs/{job_id}/retry`

Requeues a failed or cancelled job. Creates a **new attempt**, not a new job.
Returns `202` with the updated job. Refuses (409) a job that is queued or
running.

### `POST /api/v1/jobs/{job_id}/cancel`

Sets `cancel_requested`. A queued job is cancelled immediately; a running job is
cancelled at the next stage boundary. Returns `202`.

### Artifacts

`GET /api/v1/jobs/{job_id}/artifacts` lists available artifacts with byte sizes.

`GET /api/v1/jobs/{job_id}/artifact/{kind}` serves one. `kind` is a fixed enum:

| `kind` | File | Content-Type |
|---|---|---|
| `video` | `video.mp4` | `video/mp4` |
| `plan` | `plan.json` | `application/json` |
| `storyboard` | `plan.json` | `application/json` |
| `qc` | `qc.json` | `application/json` |
| `manifest` | `manifest.json` | `application/json` |
| `captions-srt` | `captions.srt` | `application/x-subrip` |
| `captions-vtt` | `captions.vtt` | `text/vtt` |
| `captions-ass` | `captions.ass` | `text/plain` |

`?download=true` sets `Content-Disposition: attachment`. The route accepts only
the enum plus a UUID; no filesystem path is ever derived from input. Unknown
kind or missing file → `404`.

Artifacts are served from the winning attempt directory (`latest`), so a retry
never changes what an earlier link pointed at.

---

## 3. Storyboards

A storyboard is immutable per version. Editing creates a new version; approval
is recorded on the version.

### `POST /api/v1/storyboards` → `201`

Body (`StoryboardGenerateRequest`): `topic` (required), `language`, `scenes`,
`mode`, `model`, `tone`, `audience`, `objective`, `aspect`, `sources`.

Returns `StoryboardVersion`: `{id, version, status, storyboard, created, updated, approved_at, approved_by, job_id}`.

`status` is `draft` until approved.

### `GET /api/v1/storyboards`

Query: `limit`, `status`. Returns `{storyboards: [StoryboardVersion]}` (latest
version of each id).

### `GET /api/v1/storyboards/{storyboard_id}`

Query: `version` (optional; default latest). Returns `StoryboardVersion`.

### `PATCH /api/v1/storyboards/{storyboard_id}/scenes/{index}`

Query: `version` (optional). Body (`ScenePatch`): any of `heading`, `body`,
`narration`, `seconds`, `visual`, `camera`, `on_screen_text`, `transition`,
`asset`.

Creates a **new version** from the specified base and returns it. `seconds` is
validated against `MIN_SCENE_SECONDS..MAX_SCENE_SECONDS`.

### `POST /api/v1/storyboards/{storyboard_id}/scenes/{index}/regenerate`

Query: `version`, `model`. Body: `{instruction, keep_heading}`. Requires
`HAROUTER_API_KEY`; otherwise `409 capability_unavailable`. Returns the new
version.

### `POST /api/v1/storyboards/{storyboard_id}/approve`

Query: `version`. Body (`StoryboardApproval`): `{approved, note, approved_by}`.
Returns the approved version. Approved versions are what `POST /jobs` will
render.

### `GET /api/v1/storyboards/{storyboard_id}/versions`

Returns every stored version for the id, newest first, with status and timestamps.

---

## 4. Assets

### `POST /api/v1/assets` → `201`

Raw binary body. Required headers:

| Header | Notes |
|---|---|
| `Content-Type` | image/jpeg, image/png, image/webp, video/mp4, video/webm, video/quicktime, audio/* |
| `X-Filename` | Display name only; sanitised, never used as a path |
| `X-License` | **Required.** Rights declaration, ≤ 200 chars |
| `X-License-Url` | Optional URL |
| `X-Attribution` | Optional attribution text |

Validation is by content:

- Magic bytes must match an allowed container.
- Images: ≤ `MAX_IMAGE_PIXELS`, ≤ `MAX_IMAGE_MB`.
- Video: ≤ `MAX_VIDEO_MB`, duration ≤ `MAX_VIDEO_DURATION_SECONDS`.
- Audio: ≤ `MAX_AUDIO_MB`.
- Stored under a UUID name; the original name is metadata only.
- `sha256` is recorded for provenance.

Missing `X-License` → `422 validation_error`. Unrecognised content → `422 media_invalid`.

### `POST /api/v1/assets/remote` → `201`

Disabled by default (`ALLOW_REMOTE_ASSETS=false`) → `403 capability_unavailable`.

When enabled: the host must match `ASSET_HOST_ALLOWLIST`; redirects beyond
`ASSET_MAX_REDIRECTS` are refused; every resolved address is checked against
loopback, private, link-local and metadata ranges before connecting.

### `GET /api/v1/assets`

Query: `limit`, `kind` (`image|video|audio`).
Returns `{assets: [...], bytes_used, limit_mb}`.

### `GET /api/v1/assets/{asset_id}` and `GET /api/v1/assets/{asset_id}/file`

Metadata and the served bytes. The stored name is a UUID; the file route accepts
only the asset id.

### `DELETE /api/v1/assets/{asset_id}` → `204`

Soft-deletes the record and removes the stored file.

---

## 5. Configuration and providers

### `GET /api/v1/config`

Everything the UI needs to build valid requests, with no secrets:

```json
{
  "models": ["deepseek-v4.1-flash-1214", "…"],
  "default_model": "deepseek-v4.1-flash-1214",
  "harouter_configured": false,
  "native_video": false,
  "native_image": false,
  "native_audio": false,
  "model_registry": [ {"id": "…", "allowed": true, "default": true,
                       "chat": true, "json": "unverified", "vision": "unverified",
                       "image": false, "audio": false, "video": false} ],
  "themes": [ {"id": "ink", "label": "Ink / mint", "accent": "#8EE7B0"} ],
  "aspects": ["9:16", "16:9", "1:1"],
  "resolutions": ["720p", "1080p"],
  "transitions": ["cut", "crossfade", "fade", "slide"],
  "caption_modes": ["card", "burn", "both", "none"],
  "voices": [ {"name": "sapi", "available": true, "license": "…",
               "voices": [], "note": "…"} ],
  "languages": ["id", "en"],
  "tones": ["neutral", "energetic", "calm", "professional"],
  "max_scenes": 6,
  "max_scene_seconds": 25,
  "max_upload_mb": 64,
  "read_only_token_enabled": false,
  "classification_note": "This studio produces AI-assisted motion graphics and licensed asset composition. It does not perform native text-to-video generation."
}
```

`themes` carries only `id`, `label` and `accent` — the accent is returned
**after** `ensure_legible()`, so the UI previews a colour that meets the
contrast floor. Full palettes are internal to the renderer.

### `GET /api/v1/models`

```json
{"models": [ {"id": "…", "allowed": true, "default": false, "chat": true,
              "json": "unverified", "vision": "unverified",
              "image": false, "audio": false, "video": false} ],
 "native_video": false}
```

Capability values are `true`, `false`, or `"unverified"`. `image`, `audio` and
`video` are `false` for every model because no probe has verified them; they
never flip to `true` without a successful live probe.

### `POST /api/v1/models/discover`

Calls `GET {HAROUTER_BASE_URL}/models`. Returns the upstream list plus which ids
are allowed locally. Requires `HAROUTER_API_KEY`.

### `POST /api/v1/models/probe`

Runs a real capability probe against a model and records the verified result.
A capability is only ever reported `true` after a successful probe.

---

## 6. System

### `GET /api/v1/system/health`

```json
{
  "api": {"version": "1.0.0-rc2", "python": "3.12.10", "platform": "…", "uptime_checked": 1798222828.28},
  "worker": {"count": 1, "alive": 1, "healthy": true, "detail": []},
  "queue": {"counts": {"queued": 0, "running": 0, "succeeded": 4, "failed": 0}, "max_pending": 15},
  "storage": {"used_bytes": 90112, "files": 1, "limit_mb": 4096, "disk_free_bytes": 42811285504, "assets_bytes": 0},
  "provider": {"configured": false, "reachable": false, "state": "unconfigured",
               "detail": "HAROUTER_API_KEY is not set"},
  "voice": {"configured": "auto", "usable": ["sapi"],
            "engines": [{"name": "piper", "available": false, "license": "…", "voices": [], "note": "…"}]},
  "render": {"ffmpeg": true, "ffprobe": true, "font": "…", "threads": 2, "fps": 24, "transition": "crossfade"},
  "pipeline": [{"key": "validate", "label": "…", "progress": [2, 6],
                "timeout_seconds": 30, "max_attempts": 1, "retryable": false}],
  "classification": {
    "motion_graphics": "available",
    "stock_composition": "upload-only",
    "native_generative_video": "unavailable (no verified provider)"
  }
}
```

`worker.alive` is the **number** of workers with a fresh heartbeat, not a
boolean. Use `worker.healthy` for the boolean verdict.

### `GET /api/v1/system/pipeline`

The stage table alone (see Architecture §4).

### `GET /api/v1/system/usage`

Provider usage: `{calls_today, daily_budget, recent: [{model, stage, ok, latency_ms, total_tokens, created}]}`.

### `GET /api/v1/system/audit`

Query: `limit`. Recent audit rows: `{created, actor, action, target, outcome, detail}`.

### `POST /api/v1/system/purge`

Query: `days` (1–3650, default 90), `dry_run` (default `true`).
Operator only. Removes jobs/artifacts/assets older than `days`. Always
audit-logged. `dry_run=true` reports what would be removed without deleting.

---

## 7. Voice

All voice endpoints run **locally**; nothing is sent to a cloud provider. When
no engine is installed the endpoint fails rather than returning silence.

### `GET /api/v1/voice/estimate`

Query: `text` (≤1200 chars, default `""`), `language` (default `id`).

```json
{
  "words": 12,
  "estimated_seconds": 4.6,
  "note": "Rule-of-thumb only; the renderer measures real audio before timing."
}
```

A planning aid only. Scene timing comes from measured audio at render time, so
this number is not authoritative.

### `POST /api/v1/voice/preview`

Body: `{"text": "...", "language": "id", "engine": "espeak", "voice_id": null}`.
Operator only. Text defaults to a per-language sample sentence.

Returns **`audio/wav`** bytes with these headers:

| Header | Meaning |
|---|---|
| `X-Voice-Engine` | Engine that produced the audio |
| `X-Voice-Duration` | Real duration in seconds |
| `X-Voice-Robotic` | `true` unless the engine is `piper` — lets the UI warn honestly |
| `Cache-Control` | `no-store` |

`409` when the requested engine is not installed or the text is too long.

---

## 8. Native generative video (optional, blocked)

The adapter exists so a verified provider can be added later. It does **not**
work today: no provider is configured and no GPU was available to verify one.

### `GET /api/v1/native-video/status`

Reports the adapter state. With no verified provider and no GPU:

```json
{
  "available": false,
  "state": "BLOCKED",
  "summary": "Native generative video is not available. ...",
  "gpu": {"detected": false, "vendor": null, "name": null, "note": "..."},
  "providers": [
    {"key": "comfyui", "available": false, "configured": false, "tested": false,
     "requires_gpu": true, "gpu_present": false, "reason": "...",
     "capabilities": {"text_to_video": false, "image_to_video": false, "audio": false}}
  ],
  "core_requires_gpu": false
}
```

`comfyui`, `wan` and `ltx` are each listed with `available: false` until one is
configured **and** tested. `core_requires_gpu` is `false`: the motion-graphics
pipeline works on CPU without any of these.

### `POST /api/v1/native-video`

Body: `{"prompt": "...", "seconds": 4, "aspect": "16:9", "provider": null}`.
Operator only. Returns **`409`** while the adapter is blocked. This is
deliberate: a `202` here would imply a capability that does not exist.

---

## 9. Automation artefact routes

### `GET /api/v1/automation/workflows`

Lists the generated n8n workflows with node counts, trigger types, active flag
and a download link.

### `GET /api/v1/automation/workflows/{filename}`

Serves one workflow JSON. `filename` must match `n8n-[a-z0-9-]+\.json`;
anything else → `404`.

---

## 10. Liveness

### `GET /health` (unauthenticated)

```json
{"status": "ok", "scope": "api only", "version": "1.0.0-rc2", "worker_check": "/api/v1/system/health"}
```

Used by the Docker healthcheck. It proves the API process is up; it does not
claim the worker is alive — that is what `/api/v1/system/health` is for.

---

## 11. Static UI

`GET /` serves `studio/static/index.html`; `/static/*` serves assets. The UI
keeps the token in page memory only and sends it as `Authorization: Bearer`.

---

## 12. Compatibility notes

- Additive fields are safe to ignore; removal or renaming is a breaking change.
- `POST /api/v1/jobs` returning `200` on replay is intentional; clients should
  treat `200` and `202` both as success.
- Error `code` values are stable identifiers. Branch on them, not on `message`.
