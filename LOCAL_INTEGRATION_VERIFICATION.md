# Local Integration Verification — Hau AI Video Studio

**Verdict: RC3 holds. No source change, no RC4.**

Checks that need no credentials were run against an **isolated local Docker
stack** (project `lumiverify`, ports 8095/5695, own volumes). The live HAROUTER
acceptance (§4.2) later ran on a second isolated stack (project `lumig3`) and
**closed G3**. No LXC was contacted and nothing was deployed. The branch
`release/lumi-v1.0-rc3` was pushed to GitHub under explicit authorisation; the
verification results below are unaffected by that push.

**Dates:** 26 December 2026 (credential-free suite) · 27 December 2026 (live G3)

---

## 1. Gate matrix

| Gate | Status | Evidence |
|---|---|---|
| **G1** Auth, validation, idempotency, queue | **PASS** | 401 without/bad token; 422 on invalid model, aspect, scenes; same `Idempotency-Key` returns the same job id; 404 for a missing UUID, 422 for a non-UUID |
| **G2** Offline demo pipeline | **PASS** | 4-scene Indonesian 9:16 720p job → `succeeded` in 22 s through all nine stages |
| **G3** Live HAROUTER | **PASS** | 1 paid chat completion (HTTP 200, 16.9 s, `deepseek-v4.1-flash-1214`) produced a schema-valid 4-scene Indonesian storyboard, which rendered a real 720×1280 H.264/AAC MP4 (ffprobe-verified, QC `passed`). See §4.2 |
| **G4** Render quality (technical) | **PASS** | Independent `ffprobe` and `loudnorm` agree with the app QC (§3) |
| **G5** Browser E2E | **PASS** | 34/34, desktop + mobile |
| **G6** MCP integration | **PASS** | 22/22 checks, 14 tools, against the same backend |
| **G7** n8n automation | **PASS** | 6/6 valid, 6/6 imported, 0 active, one real end-to-end execution → `succeeded` |
| **G8** LXC deployment | **BLOCKED** | Procedure written and script-verified; **not executed**. Needs your infrastructure |
| **G9** Error handling | **PASS** | 12/12 provider/render/asset scenarios + cancel + worker restart (§5) |
| **G10** Security | **PASS** | 0 credentials, loopback-only ports, no video claim (§6) |
| **G11** Unit + integration | **PASS** | 75/75 |
| Native generative video | **UNAVAILABLE BY DESIGN** | No GPU, no verified provider. Adapter reports `available: false`; endpoint returns `409`. Not a gate |

**This project does not generate video with HAROUTER and never claims to.** The
adapter speaks exactly two endpoints — `POST /chat/completions` and
`GET /models` — and produces **storyboard text**. All nine capability entries
record `video: False, image: False, audio: False`.

---

## 2. Release state — RC3 preserved

The working tree was compared file-by-file against the RC3 archive (243 files):

| | Count |
|---|---|
| Byte-identical | 92 |
| CRLF-only difference (checkout artifact, content identical) | 150 |
| **Real content difference** | **1** |

The single real difference is `.gitignore`: the working tree is a strict
**superset** of the archived version, adding `node_modules/`, `_baseline/`,
`*.log`, `logs/`, `.DS_Store`, `Thumbs.db`, `*.sqlite3*`. That is the deliberate
security addition made when publishing to GitHub. It ignores *more*, never less.

**No reproducible defect was found, so no source change was made and no RC4 was
created.** RC3 remains the release:

| | |
|---|---|
| Branch | `release/lumi-v1.0-rc3` |
| ZIP SHA-256 | `3c16dea5f97011a8a5bc565899d8c17dd3dcf83e740ec1913baabf676c44c2d4` |
| Files | 243 (archive) / 246 (repo: + `FINAL_HANDOFF.md`, `EXTERNAL_LXC_DEPLOYMENT.md`, `.gitattributes`) |

The branch tip moves as documentation is corrected, so verify the branch name and
the ZIP digest above rather than a hardcoded commit SHA. `EXTERNAL_LXC_DEPLOYMENT.md`
and `.gitattributes` are new files, not modifications; `.gitignore` is extended
additively. No source file differs from the RC3 archive, so the archive digest is
unchanged and no repackaging is required.

---

## 3. Demo pipeline and render quality

Job `49c686a7-408f-43a5-8892-991b6c3b58ab` — topic *"Bagaimana kecerdasan
buatan membantu mengotomatisasi proses bisnis"*, `language=id`, `aspect=9:16`,
`resolution=720p`, `scenes=4`, `template=explainer`, `mode=demo`, `voice=espeak`.

Result: **`succeeded`** in 22 s. Stages: validate → storyboard → assets → voice →
subtitles → compose → render → qc → finalize.

The QC report is honest about provenance — `generator: demo`, `model: ""`. It
does **not** claim a live AI storyboard.

### Technical QC — measured, not asserted

| Property | App QC | Independent measurement |
|---|---|---|
| Container | MP4 | MP4 |
| Video codec | h264 | **h264**, yuv420p |
| Audio codec | aac | **aac**, 48 kHz, mono |
| Dimensions | 720×1280 | **720×1280** |
| Frame rate | 24.0 | **24/1** |
| Duration | 25.856 s | **25.856000 s** |
| A/V drift | 0.0 s | audio duration 25.856 s |
| Loudness | −17.2 LUFS | **−17.22 LUFS**, TP −1.15 dBTP, LRA 5.20 |
| Black-frame ratio | 0.0 | — |
| Subtitle cues | 6 | — |
| File size | 668 281 bytes | **668 281 bytes** |

App QC checks: **12/12 passed** (`has_video`, `has_audio`, `h264`, `aac`,
`dimensions`, `duration`, `fps`, `pix_fmt`, `non_empty`, `av_sync`,
`black_frames`, `loudness`). Zero warnings.

The independent `ffprobe` and `loudnorm` runs were executed inside the container
against the actual file — not the app's own numbers — and agree exactly.

### Subjective visual quality — NOT assessed

No frame was reviewed by a human or a vision model. The template system was
validated structurally (7/7 templates produce QC-passing MP4s, `grain`,
`vignette` and `letterbox` behave as specified), but **whether the output looks
*good* is a judgement call this report does not make**. Treat visual quality as
unverified.

The artifact was left in the isolated volume and removed with the stack; it was
**not** written to `examples/` because it is demo content, not a live AI result.
No file named `harouter-live-*` exists anywhere, and none should.

---

## 4. Missing-key behaviour (the G3 evidence available without a key)

```
POST /api/v1/jobs  {mode: "harouter"}
  -> 409  {"detail":"Configure HAROUTER_API_KEY first",
           "code":"conflict","retryable":false}
```

```
GET /api/v1/system/health
  -> provider: {"configured": false, "reachable": false,
                "state": "unconfigured",
                "detail": "HAROUTER_API_KEY is not set",
                "base_url": "https://api.harouter.my.id/v1"}
```

It refuses and **never silently falls back** to demo content. Demo mode makes
zero network calls and needs no key.

### 4.1 G3 acceptance attempt — 26 December 2026, BLOCKED

The live acceptance run was attempted and **could not start**. The runtime key is
absent from every legitimate location:

| Location checked | Result |
|---|---|
| `.env` (`HAROUTER_API_KEY=`) | present but **empty** |
| `Process` / `User` / `Machine` environment | **absent** |
| Any other `.env*` file in the tree | none carries a value |

`studio.providers.harouter.health_check()` therefore returns
`{"configured": false, "state": "unconfigured"}` and no network request was made.
**Zero paid requests were issued.** `GET /models`, the live storyboard, the
FFmpeg render and the n8n/MCP checks were **not run**, because every one of them
depends on that storyboard. G3 stays **BLOCKED**; it is not PASS and it is not
FAIL — it was never exercised.

No source defect was found, so nothing was changed for this attempt.

### 4.2 G3 live acceptance - 27 December 2026, **PASS**

Run against an isolated stack (compose project `lumig3`, ports 8095/5678, own
volumes). **One paid chat completion was used in total**, for two rendered jobs.

**Budget discipline.** `HAROUTER_MAX_RETRIES` was set to `0` and
`HAROUTER_DAILY_CALL_BUDGET` to `3` for the run. Note: `.env` briefly contained
`HAROUTER_DAILY_CALL_BUDGET` **twice** (3 and 200); because `env_file` semantics
let the **last** value win, the effective budget would have been 200. The
duplicate was removed before any call was made. `POST /api/v1/models/probe`
loops all eight allowlisted models and was deliberately **not** called.

| Step | Result |
|---|---|
| Provider status | `configured: true`, `reachable: true`, `state: ok`, latency **422 ms**, 22 models |
| `deepseek-v4.1-flash-1214` at provider | **present** in live `GET /models` (22 ids returned) |
| Paid request #1 - storyboard | **HTTP 200**, **16 870 ms**, 600 prompt + 1 229 completion tokens, `stage=storyboard` |
| Schema validation | **PASS** - pydantic `Storyboard` accepted; `generator=harouter`, `model=deepseek-v4.1-flash-1214`, `language=id`, 4 scenes, 38 s total |
| Approval | **PASS** - `status=approved`, `approved_by=g3-acceptance` |
| Render (direct API) | job `9bcd025f` **succeeded** |
| Render (via n8n) | job `311b403d` **succeeded**, **no additional provider call** |
| Provider calls after both jobs | still **1** row in `provider_usage` |

**Rendered artifact** (`/data/artifacts/9bcd025f-f1d6-4526-8bcc-b4d9fd097324/attempt-1/video.mp4`,
1 011 962 bytes, SHA-256 `204b55f115eca3d93e7d02ee3b9c7ffe8959458936e105c556a073c7f50fb04b`):

| Property | Value |
|---|---|
| Container | MP4 (`mov,mp4,...`), 38.293 s, 211.4 kbps |
| Video | **H.264 High**, **720×1280** (9:16), `yuv420p`, **24 fps**, 883 frames |
| Audio | **AAC**, 48 000 Hz, mono, 38.293 s |
| A/V drift | **0.0 s** |
| Loudness | **-17.0 LUFS** integrated, true peak **-0.9 dBFS** (independently re-measured with `ebur128`) |
| Black frames | **0.0 %** |
| Subtitles | 9 cues burned in (`captions_mode: burn`), all readable, max 16.67 cps |
| Voice | `espeak` engine, Indonesian voice `id` (espeak-ng) |

**Quality control** - `qc.json` `passed: true`, `warnings: []`, all twelve checks
true (`has_video`, `has_audio`, `h264`, `aac`, `dimensions`, `duration`, `fps`,
`pix_fmt`, `non_empty`, `av_sync`, `black_frames`, `loudness`). Four frames
extracted at 3/12/22/33 s were inspected by eye: correct Indonesian headings from
the AI storyboard, scene counter (`01/04`…`03/04`), burned captions and progress
bar. `silencedetect` found one 2.9 s inter-scene pause and no dead audio.

**n8n** - the shipped `automation/n8n-manual-video.json` imported cleanly. Its
body is hardcoded to `mode: 'demo'`, so a variant of the same HTTP node was
imported to pass the real `storyboard_id`. Executed from inside the n8n container
with its own `$env` resolution: `POST http://api:8000/api/v1/jobs` ->
**202 Accepted in 71 ms**, job `311b403d`, `mode=harouter`, storyboard v1.

**MCP** - all four tools returned HTTP 200 (14 tools registered):
`get_job_status` -> `succeeded`, progress 100, `error: null`;
`inspect_quality_report` -> `passed: true` with the metadata above;
`get_storyboard` -> `approved`, `generator=harouter`, 4 scenes.

**Honesty note.** HAROUTER supplied **storyboard text only**, via
`POST /chat/completions`. The MP4 was produced by the local FFmpeg worker from
generated motion-graphics cards; QC records
`classification: "AI-assisted motion graphics"` and
`native_generative_video: false`. No model here generates video, and this
document does not claim it does.

---

## 5. Error handling

Twelve scenarios exercised against the **real adapter code** with
`httpx.MockTransport` — no paid requests:

| Scenario | Observed | Result |
|---|---|---|
| Invalid API key (401) | `ProviderAuthError` | PASS |
| Read timeout | `ProviderTimeoutError` | PASS |
| Rate limit (429 + `Retry-After`) | `ProviderRateLimitError` | PASS |
| Invalid model (404) | `ProviderError`, `retryable=False` | PASS |
| Non-JSON body | `ProviderSchemaError` | PASS |
| Parseable JSON, invalid storyboard | `ProviderSchemaError` | PASS |
| Server error (500) | `ProviderError` | PASS |
| Connection refused | `ProviderUnavailableError` | PASS |
| Failed render | `RenderError` | PASS |
| Missing asset | `MediaError` | PASS |
| Unauthorized file type | `MediaError` (rejected at `classify()`) | PASS |
| `list_models` on 500 | returns `{"ok": False}`, never raises | PASS |

Against the live stack:

| Scenario | Result |
|---|---|
| Cancel a queued job | `202` → status `cancelled`; a later poll still reports `cancelled` |
| Restart the worker mid-queue | job `261eb33e-…` → `succeeded`, attempt 1; worker re-registered `1 alive of 1` |
| API auth | no token → `401`; bad token → `401` |
| Validation | invalid model → `422`; bad aspect → `422`; `scenes: 0` → `422` |
| Unknown job | valid-but-missing UUID → `404`; non-UUID → `422` |

Offline demo mode still works throughout — every one of these ran with
`HAROUTER_API_KEY` empty.

---

## 6. Security re-verification

| Check | Result |
|---|---|
| Credential-shaped strings (`sk-`, `ghp_`, `AKIA`, PEM private key) | **0 found** |
| `.env.example` secret values | all length **0** |
| `.env` tracked | **no** — gitignored, and excluded by `package.py` (`EXCLUDE_NAMES`) |
| Published ports | `127.0.0.1:${STUDIO_PORT:-8080}` and `127.0.0.1:${N8N_PORT:-5678}` — **no non-loopback binding** |
| Adapter endpoints | `POST /chat/completions`, `GET /models` — **nothing else** |
| Capability registry | 9 entries, all `video/image/audio: False` |
| `deploy.sh` guards | rejects short token, world-readable `.env`, busy port, lost loopback binding |

No secret was requested, displayed, logged or committed at any point.

---

## 7. n8n (isolated stack)

| Step | Result |
|---|---|
| `validate_workflows.py` | **6/6 workflows valid**, all `active=False` |
| Import via `n8n import:workflow` | **6/6 imported** |
| Active count after import | **0 of 6** — nothing scheduled |
| Execute `n8n-manual-video` | `status: success`, `lastNodeExecuted: Queue Studio Video` |
| Resulting studio job | `55d96690-…` → **`succeeded`**, 3 scenes, `language=id`, `mode=demo`, QC passed (720×1280, 18.048 s, h264/aac) |

n8n is an ordinary authenticated API client here. It did not bypass validation or
the queue: the job it created is indistinguishable from one submitted by hand and
went through the same claim/attempt/render path.

---

## 8. What this report does not claim

- **No LXC was contacted.** G8 stays BLOCKED until you run
  `EXTERNAL_LXC_DEPLOYMENT.md` A—N and `smoke.sh` passes.
- **Exactly one live HAROUTER call was made** (§4.2): one storyboard, 16.9 s,
  600+1229 tokens. No cost figure is claimed, because pricing was never
  confirmed. No second model was benchmarked.
- **Frame review was visual, by the operator running the test**, not an
  independent human or model review. Technical QC plus four inspected frames.
- **No LXC timing.** The 22 s / 12 s figures are from the development Docker host.
- **No native generative video.** Not available by design.

---

## 9. Next actions

1. Deploy to your LXC using `EXTERNAL_LXC_DEPLOYMENT.md` (A–N) and run
   `bash scripts/smoke.sh`. That clears G8 — the last open gate.
2. G3 is **closed** (§4.2). To re-run it, keep the key in `.env` on the host only
   and note that each new storyboard costs one paid call; reuse an approved
   `storyboard_id` to render more videos for free. If a live call fails, report
   the error verbatim — do not substitute demo output.
3. If you want `EXTERNAL_LXC_DEPLOYMENT.md` shipped inside the release, say so and
   I will repackage and regenerate the SHA-256 (the digest will change).
