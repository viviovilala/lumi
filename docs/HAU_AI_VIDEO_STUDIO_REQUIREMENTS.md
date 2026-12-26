# Hau AI Video Studio — Research & requirements
**Baseline:** v1.0.0-rc2 | **Date:** 26 December 2026 (WIB) | **Status:** release candidate, verified on a Docker host, not yet deployed to the operator's LXC.

> **What changed from v1.0.0-rc1.** rc2 closes the one open security finding
> (DNS rebinding on remote asset import), adds seven content templates, a
> voice-preview endpoint and a deliberately blocked native-video adapter, runs
> a dependency CVE audit, and ships six real sample MP4s rendered inside the
> release container plus nine LXC lifecycle scripts. No architectural change:
> FastAPI + SQLite WAL + FFmpeg, and a v0.1 database still upgrades in place.
>
> **What changed from v0.1.** v0.1 was a working starter. v1.0 adds a versioned
> storyboard workflow, an asset library with licence provenance, local TTS,
> subtitles in three formats, a capability registry that never overclaims, a
> full single-page studio UI, six importable n8n workflows, a 14-tool MCP
> server, and a hardened container. The architecture did not change: FastAPI +
> SQLite WAL + FFmpeg. Every addition is layered on the v0.1 contract, and a
> v0.1 database upgrades in place.
>
> **What did not change.** The studio still does **not** generate video with an
> AI model. It produces AI-assisted motion graphics and composes licensed
> assets. Native text-to-video remains unavailable because no provider has been
> verified to offer it. This distinction is enforced in code and in the UI.

## 1. Product objective
Build a personal/internal self-hosted video production platform on a Linux LXC.
The existing HAROUTER PAID subscription is used for language-model calls. OpenCode is a development tool, not the runtime scheduler. The studio must still render MP4 when a paid API is unavailable, with an explicitly labeled deterministic demo.
A "proper AI video" is ambiguous: baseline is AI-assisted motion typography (not Veo-like footage). Later modes must support narrated faceless videos with licensed visual assets and optionally generative footage on a GPU host.

**Three capability classes, kept distinct throughout the product:**

| Class | Meaning | v1.0 status |
|---|---|---|
| A. AI-assisted motion graphics | Storyboard text (optionally from HAROUTER) rendered as animated typographic cards with FFmpeg | **Available**, verified end to end |
| B. Licensed asset composition | Operator-uploaded images/video with a licence declaration, composed into scenes | **Available (upload-only)**; remote import off by default |
| C. Native generative video | A model producing footage from a text prompt | **Unavailable** — no verified provider, never claimed |

## 2. Repository research and selection
Research method: compare public upstream README, package metadata and licenses accessible by web search. This is a desk review, not an audited clone/build of upstream commits. No third-party repo source, model weights, stock media or music was copied into this starter. Before incorporating upstream code, inspect a pinned commit, run its tests, audit dependencies and preserve notices.

| Candidate / upstream | Relevant features | Fit for Hau | License / constraint | Decision |
|---|---|---|---|---|
| [MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) | end-to-end text/script, stock footage, voice-over, subtitles, API | strong pipeline reference; more providers and dependencies than minimum | [MIT](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/LICENSE); media/provider terms separate | P1 reference; evaluate adapter or selected modules |
| [Shortmill](https://github.com/AstralunaProject/shortmill) | self-hosted REST/MCP, FFmpeg, captioned short videos, natural voice | particularly close to LXC target; no headless Chrome rendering; API compatible with short-video-maker per upstream | MIT per README; assets and TTS terms separate | top P1 integration candidate; benchmark before adoption |
| [short-video-maker](https://github.com/gyoridavid/short-video-maker) | API/MCP, Remotion, Kokoro, stock footage | useful interface pattern; heavier browser renderer; upstream reported archived by successor | MIT per package.json; Remotion separate | reference only; confirm maintenance status |
| [n8n](https://github.com/n8n-io/n8n) | workflow automation, triggers, schedules, HTTP | strong for personal/internal workflow integration | [Sustainable Use License](https://github.com/n8n-io/n8n/blob/master/LICENSE.md); [license FAQ](https://support.n8n.io/article/can-i-use-your-license-for-my-use-case) | optional service, genuine imported workflow |
| [Python MCP SDK](https://github.com/modelcontextprotocol/python-sdk) | typed tools, stdio/HTTP transport | avoids duplicated pipeline | MIT; baseline uses v1 FastMCP API, v2 migration separate | local stdio adapter |
| [FFmpeg](https://ffmpeg.org/) | encoding, compositing, concatenation, probing | lowest friction CPU-first MVP | [LGPL/GPL depending on build](https://ffmpeg.org/legal.html), libx264 is GPL component | default renderer; installed separately by Docker build |
| [Remotion](https://github.com/remotion-dev/remotion) | React composition, preview, animation, renderer | excellent optional motion-design engine | [license terms/pricing](https://www.remotion.dev/docs/license/pricing), eligibility depends on headcount/use case | P2 optional, not mandatory |
| [Wan2.1](https://github.com/Wan-Video/Wan2.1) | actual text-to-video; upstream claims 1.3B uses 8.19 GB VRAM | unsuitable for unknown CPU-only LXC; GPU needed | review code/model-specific licenses; measure GPU throughput | P3 optional worker |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI) | graph orchestration for image/video models | useful GPU service candidate | verify exact license and each custom node/model | evaluate in P3 |

Additional source: [MoneyPrinterTurbo English README](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/README-en.md), [Shortmill README](https://github.com/AstralunaProject/shortmill/blob/main/README.md), [short-video-maker package metadata](https://github.com/gyoridavid/short-video-maker/blob/main/package.json), [Wan2.1 upstream](https://github.com/Wan-Video/Wan2.1). Findings reviewed on 25 Dec 2026. No stars, activity date, benchmark or exact upstream revision claimed without evidence.

### 2.1 Selection rationale
Use a small original Python service with one stable REST contract. Shortmill and MoneyPrinterTurbo are not dependencies yet, because the current environment could not install and test their complete upstream builds. A future adapter can replace the rendering core without changing the studio or n8n.
Use n8n *outside* the rendering process: n8n schedules/enqueues, worker renders, API owns persisted job state. MCP is a convenience interface for agents, not a replacement for the scheduler.
Prefer CPU-first stages on a single Linux host. SQLite WAL plus atomic job claims is sufficient for the initial single-user, single-worker workload. PostgreSQL + Redis are upgrade paths when measured workload or scaling demands them.

## 3. Scope and roadmap
Status legend: **done** = implemented and verified by a test; **partial** = implemented but a gate is blocked; **backlog** = not built.

| Priority | Deliverable | v0.1 | v1.0 |
|---|---|---|---|
| P0 | responsive studio, bearer token, theme + ratio + resolution + scene count, configuration without exposed provider secrets | implemented | **done** — full SPA, 34/34 E2E |
| P0 | deterministic demo and HAROUTER OpenAI-like chat/completions planner, strict validated JSON | implemented; live HAROUTER pending | **done** (demo) / **blocked** (live HAROUTER: no key) |
| P0 | persistent SQLite queue, claim, progress, timeout lease and manual retry | implemented | **done** — 74 tests |
| P0 | motion-card scene composition, typography, slow zoom, silent or optional local TTS, MP4 with QC | implemented; eSpeak unavailable in test host | **done** — espeak-ng in container, real renders QC'd |
| P0 | listing, preview, download, plan and QC JSON | implemented; UI untested | **done** — UI E2E covers all of it |
| P0 | Docker Compose for LXC + preflight + smoke script | authored; Docker run pending | **done** — image built, stack ran, smoke passed; nine lifecycle scripts shipped |
| P0 | optional n8n workflow, default inactive; enqueue and idempotency per day | authored, import pending | **done** — 6 workflows imported into n8n 3.8.2, executed, job queued, replay returned 200 |
| P0 | optional local stdio MCP adapter | authored; test pending | **done** — 14 tools, 22/22 integration checks |
| P1 | approved editable storyboard, source research/citations, stock image/video adapter, UGC upload rights metadata | backlog | **done** — versioned storyboards, edit/approve, asset library with `X-License`, remote import behind allowlist |
| P1 | improved human-sounding TTS, time-aligned captions/SRT, scene-level edits, media timeline, cancel & resumable retries, preview thumbnails | backlog | **partial** — piper/espeak/SAPI engines, SRT+VTT+ASS, scene edits, cancel, retries all done; word-level alignment **not** done |
| P1 | idempotent scheduled publishing only after explicit review, quotas, cleanup, storage and backup monitoring | backlog | **partial** — quotas, purge, audit done; publishing **not** built by design |
| P2 | React/Next.js redesign if needed; Remotion adapter with license review; rich animation, transitions and brand kits | backlog | **backlog** — five themes and four transitions added; no React rewrite |
| P2 | PostgreSQL / Redis / worker concurrency and RBAC if justified by load | backlog | **backlog** — measured load does not justify it |
| P3 | ComfyUI / Wan or other approved generator, GPU worker, image-to-video & temporal consistency, cost limits | backlog | **backlog** — needs a GPU host and a verified provider |

**Non-goals at v1.0:** direct video generation from HAROUTER; automatic research/verification; photorealistic footage; cloned paid interfaces; automatic posting; provider music downloads; multi-user public hosting; advanced editor; 4K; word-level subtitle alignment; a built-in neural TTS voice model.

## 4. Architecture
```text
Studio browser / n8n (schedule) / MCP (agent)
                        |
            authenticated POST /api/v1/jobs
                        |
                FastAPI REST boundary
                        |
               SQLite local WAL queue
                        |
              worker (claim + lease)
                        |
    demo or HAROUTER planner -> Plan schema
                        |
        Pillow cards + optional eSpeak NG
                        |
           FFmpeg segments -> concat
                        |
            FFprobe QC -> MP4 + JSON
                        |
              API -> preview/download
```
The API binds localhost on host; containers communicate on Compose network. OpenCode operates on code repo with no mandatory production access. Use SSH forwarding for remote UI. Separate future GPU worker over authenticated internal network, not public endpoints.

### 4.1 Service interfaces
- Planner input is a typed JobRequest. Output Plan: title + ordered Scene array.
- Renderer accepts only validated plan and local job directory. All subprocess arguments are lists, not shell interpolation; no model-generated arbitrary commands.
- Storage: data/jobs.sqlite3; data/artifacts/{UUID}/attempt-{n}/plan.json, scene PNG, output video.mp4, qc.json. Intermediate WAV/segments removed after success; failed attempts retained for debugging.
- API returns generated data, never filesystem path or provider secret. Artifact route only accepts enum-like names and UUID.
- Lease 900s; refresh at stage boundaries. Each provider call and render subprocess has bounded timeout. If worker dies, next worker claim marks expired running job failed. Explicit retry creates separate attempt, stale attempt cannot update state.
- Idempotency key is global for single user and persists; same payload returns existing job; conflicting payload yields 409.
- Default queue limit 15 pending/running. Maximum six scenes and 25s actual per narrated scene. Worker one process.
- HAROUTER base URL configurable only via operator environment. Request timeout 90 seconds, no hidden model fallback, no provider calls in demo. Available model IDs from user's list; starter allowlist is subset plus operator default; expand after model capability tests. Verify provider terms for automation and rate limits.

## 5. Requirement specifications & acceptance criteria
Verified = proven by an automated test or a real render. Each row's evidence is in `TEST_REPORT.md`.

| ID | Requirement | Acceptance criteria | v1.0 |
|---|---|---|---|
| FR-01 | authenticated studio | unauthorized API returns 401; /health exposes only API process health; key never in frontend assets | **verified** — constant-time compare, boot-time length check, token in page memory only |
| FR-02 | create job | valid topic 3–500 chars, 2–6 scenes; invalid returns 422; API returns 202 + UUID | **verified** — 202 new / 200 replay / 409 conflict |
| FR-03 | select mode | demo makes no paid calls; live mode fails 409 without key; live provider errors fail visibly | **verified** (demo) — live path blocked on key |
| FR-04 | planner | validated JSON title and scene count; headings/body/narration bounded; malformed result fails rather than executing instructions | **verified** — strict extraction, invented citations stripped |
| FR-05 | queue | states queued/running/succeeded/failed; atomic claim, durable state, idempotent schedule; failed-only retry | **verified** — plus `cancelled`, lease recovery, attempt isolation |
| FR-06 | render | 720/1080 short side, 9:16 or 16:9, H.264 video, AAC audio, 24 fps, final MP4 with faststart | **verified** — ffprobe on real output, 4 resolutions/aspects |
| FR-07 | subtitles | scene-level narration text drawn as caption; no word-level alignment yet | **verified** — card, burn, both, none; SRT/VTT/ASS; 14 % margin clears the rail |
| FR-08 | voice | no voice or local engine; adjust segment duration to actual narration; explicit fail if missing speaker or >25 s | **verified** — piper/espeak-ng/SAPI/say selection, 0.47 s per scene |
| FR-09 | output | plan and QC JSON; MP4 available only after success; invalid kind 404; path traversal rejected | **verified** — fixed enum, UUID-only, traversal tests |
| FR-10 | progress | web polling of job list, status/progress label, preview and download | **verified** — 34/34 E2E desktop + mobile |
| FR-11 | automation | import n8n sample, execute manual run, confirm same-day idempotency, activate only after review | **verified** — 6 workflows in n8n 3.8.2, executed, replay 200 |
| FR-12 | MCP | agent tools enqueue/list/status/plan via authenticated REST; no standalone bypass of queue | **verified** — 14 tools, 22/22, no shell tool |
| NFR-01 | resource | target 4 vCPU/4–8 GB RAM, 20 GB free; actual LXC benchmark mandatory; worker limit 2 CPU/2 GB | **partial** — measured on a Docker host, not the LXC |
| NFR-02 | security | token ≥ 24 chars random; localhost default; secret env 0600; no arbitrary downloads, shell commands or uploads; do not expose publicly | **verified** — see `SECURITY_REVIEW.md` |
| NFR-03 | resilience | bounded timeouts, lease recovery, no overwrite of successful attempts; backup stopped volumes; no automatic retry of chargeable calls | **verified** — backup/restore drilled |
| NFR-04 | legal | no shipped music/stock footage/model weights; record license and provenance before adding assets; n8n and Remotion terms apply | **verified** — `X-License` required, provenance stored |
| NFR-05 | operational | Compose preflight, persistent volume, logs, reproducible dependency versions; retain rollback image and snapshot | **verified** — `ROLLBACK.md`, pinned deps |
| NFR-06 | privacy | prompts leave server only with explicit HAROUTER mode; never send secrets/PII intentionally; local artifacts accessible to shared-token operator | **verified** — demo mode makes zero network calls |

## 6. API contract
All /api/v1 routes require `Authorization: Bearer <STUDIO_API_TOKEN>`. `/health` and the static UI are reachable without a token but the port binds to localhost.
Full request/response shapes, error codes and the idempotency semantics are in `API_CONTRACT.md`. The route list below is the v1.0 surface (32 API routes plus the static UI).

| Area | Routes |
|---|---|
| Liveness | `GET /health` |
| Jobs | `POST /api/v1/jobs`, `GET /api/v1/jobs`, `GET /api/v1/jobs/{uuid}`, `POST …/retry`, `POST …/cancel` |
| Artifacts | `GET /api/v1/jobs/{uuid}/artifacts`, `GET …/artifact/{kind}` |
| Storyboards | `POST /api/v1/storyboards`, `GET /api/v1/storyboards`, `GET …/{uuid}`, `GET …/versions`, `PATCH …/scenes/{i}`, `POST …/scenes/{i}/regenerate`, `POST …/approve` |
| Assets | `POST /api/v1/assets`, `POST /api/v1/assets/remote`, `GET /api/v1/assets`, `GET …/{uuid}`, `GET …/{uuid}/file`, `DELETE …/{uuid}` |
| Configuration | `GET /api/v1/config`, `GET /api/v1/models`, `POST /api/v1/models/discover`, `POST /api/v1/models/probe` |
| System | `GET /api/v1/system/health`, `/usage`, `/audit`, `/pipeline`, `POST /api/v1/system/purge` |
| Automation | `GET /api/v1/automation/workflows`, `GET …/{filename}` |

Example payload: `{"topic":"Cara belajar SQL","mode":"demo","language":"id","aspect":"9:16","resolution":"720p","scenes":3,"voice":"none","theme":"ink"}`.

`POST /api/v1/jobs` returns **202** for a new job and **200** when an `Idempotency-Key` replays an existing job with an identical body; a different body under the same key returns **409**. Both statuses mean success to a client.

Default live model `deepseek-v4.1-flash-1214` is a provisional choice, not benchmarked. Use GLM 5.3 and deepseek-v4.1-flash-1017 as comparators after live access.

## 7. Deployment strategy
See README.md commands. First deploy in a fresh dedicated unprivileged LXC with Docker already configured, or use VM if nested containers unsupported. No changes to existing containers, host security profiles, privileged flags, host mounts or network routing without permission. Do not expose ports directly on all interfaces. Check LXC disk and memory actual resources; keep single render worker. No GPU assumed. Start demo first, verify smoke, then set paid API key privately, test one small live job, then activate n8n.
If Docker is unavailable use Python venv, apt packages and two terminal processes as documented. Neither option has been run on user's actual LXC.

## 8. Test / release gates
Measured outcome per gate. PASS means the check ran and succeeded on this artifact; FAIL means it ran and failed; BLOCKED means it could not run for a stated reason.

| Gate | Check | Outcome |
|---|---|---|
| G0 | static compile, JS syntax, shell syntax, JSON/YAML structure, secret scan, archive integrity | **PASS** — 6/6 workflows validated, both compose files parse, no secrets in tracked files |
| G1 | local tests for schema, auth, idempotency, lease/retry, real FFmpeg/FFprobe output | **PASS** — 75/75 tests |
| G2 | Docker compose config/build/start, health, smoke | **PASS** — image built, stack healthy, smoke passed, real render QC'd |
| G3 | live HAROUTER models: list, tiny chat, JSON validation, latency/tokens/costs | **BLOCKED** — no runtime `HAROUTER_API_KEY`; paid calls not authorised. Operator must supply a key securely. |
| G4 | eSpeak ID/EN render, verify audio nonzero and duration | **PASS** — espeak-ng in container, 6/6 samples, −16.9…−17.6 LUFS, A/V sync within tolerance |
| G5 | actual n8n import/execution and MCP initialize/list/call; duplicate schedules and failures | **PASS** — 6 workflows imported into n8n 3.8.2 and executed; MCP 22/22; 6/6 workflows revalidated |
| G6 | UI E2E browser desktop/mobile, maximum text and 1080p, playback/download/retry | **PASS** — 34/34 at 1440×900 and 390×844 |
| G7 | backup/restore, disk cleanup, threat model, dependencies/license checks | **PASS** — backup/restore drilled; `pip-audit` run (mcp 1.29→1.30 cleared 5 advisories; one accepted Pillow advisory, see `SECURITY_REVIEW.md` §14) |
| G8 | LXC deployment on the operator's host | **BLOCKED** — host not accessible; deployment not authorised |

## 9. Enhancement path for OpenCode
1. Read AGENTS.md, this requirements document, README and TEST_REPORT. Run local tests before edits.
2. Add real provider probe after key configured; gather evidence instead of speculating.
3. Evaluate Shortmill and MoneyPrinterTurbo in a separate scratch clone pinned to commit; record dependency/security/license/CPU metrics, compare with baseline and add adapter only if gain proven.
4. Add approved storyboard + media provenance; source-backed scripts; local upload validation. Add licensed stock footage provider or original video imagery. Make network requests opt-in with domain allowlists, limits and authentication.
5. Improve TTS/caption timing and rendering quality. Provide QC for audio, black frames, resolution, duration, missing assets. Human review remains mandatory before publication.
6. Validate actual LXC budget; upgrade DB/queue only if measured throughput requires it. Add optional GPU job protocol then test with real assigned hardware.
7. Release candidate: test report, dependency and image digest locks, zip, migration and rollback, no force-push.
