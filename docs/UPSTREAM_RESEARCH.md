# Upstream Research — evidence-based review (2026-12-25)

Scope: read-only upstream research for the Hau AI Video Studio CPU-first starter. No upstream
repository was cloned, installed, built, or executed. No model weights, music, or stock media were
downloaded. Every SHA, date, license excerpt and dependency line below was fetched on
**2026-12-25** from GitHub (`git ls-remote`, GitHub API, `raw.githubusercontent.com`) at the pinned
commit listed in each card. Items that could not be proven from those sources are marked
**UNVERIFIED**.

Temp scratch dir (outside the project, per AGENTS.md): `C:\Users\Haura Taqiya\AppData\Local\Temp\opencode\upstream`.

## 1. Method

### 1.1 What was actually executed

| Step | Command (abbreviated; PowerShell) | Result |
|---|---|---|
| Default branch + HEAD SHA | `git ls-remote --symref https://github.com/<owner>/<repo> HEAD` | branch + 40-char SHA for all 8 repos |
| Branch/tag counts | `git ls-remote --heads <url>` / `git ls-remote --tags <url>` | counts recorded below |
| Repo metadata | `curl.exe -sL https://api.github.com/repos/<owner>/<repo>` parsed with `python -c` | default_branch, archived, license spdx, stars, size_kb, created_at, pushed_at, language |
| Commit date | `curl.exe -sL https://api.github.com/repos/<owner>/<repo>/commits/<sha>` | committer/author date (UTC) + subject line |
| File content | `curl.exe -sL https://raw.githubusercontent.com/<owner>/<repo>/<sha>/<path>` | LICENSE, README, requirements.txt, pyproject.toml, package.json, source files |
| File trees | `curl.exe -sL "https://api.github.com/repos/<owner>/<repo>/git/trees/<sha>?recursive=1"` | path inventory (MPT 859 files, shortmill 86, SVM 110, Remotion 17166, python-sdk root, ComfyUI root, Wan root) |
| Specific tags | `git ls-remote --tags <url> \| Select-String <pattern>` | tag SHAs for release cross-checks |
| Tag vs HEAD | GitHub API `compare/<tag>...<branch>` | MPT v1.3.13 is 80 commits behind HEAD; shortmill v0.1.1 tag == `main` HEAD |
| python-sdk releases | `curl.exe -sL "https://api.github.com/repos/modelcontextprotocol/python-sdk/releases?per_page=5"` | v2.4.1 (2026-12-21), v2.4.0, v2.3.0, v2.2.0, v1.30.0 |
| Existence checks | `curl.exe -sL -o NUL -w "%{http_code}" <raw url>` | `src/mcp/server/fastmcp/__init__.py`: 200 at v1.29.0, **404** at HEAD and v2.0.1; `src/mcp/server/mcpserver.py`: 404 at v2.0.1 (moved/renamed) |
| n8n docs | webfetch `https://docs.n8n.io/hosting/installation/server-setups/docker-compose/` and `.../digital-ocean/` | self-hosting guidance, SQLite default, "stable 3.7.6 / beta 3.8.2" banner |
| Local context | read README.md, docs/TEST_REPORT.md, docs/THIRD_PARTY.md, docs/HAU_AI_VIDEO_STUDIO_REQUIREMENTS.md, requirements*.txt, compose.yaml, studio/api.py, studio/render.py, automation/mcp_server.py | integration target is FastAPI + SQLite WAL + FFmpeg (`libx264`/`aac`) |

### 1.2 What was NOT done (therefore NOT verified)

- No `git clone`, no `npm ci`, no `pip install`, no `docker build`, no upstream test run, no render
  benchmark, no model weight download or inspection. Runtime claims (CPU time, RAM, output quality)
  are therefore **desk-reviewed only**; upstream README numbers are quoted, not reproduced.
- GitHub API unauthenticated metadata (stars, size) is a snapshot at 2026-12-25 and changes.
- Remotion GPU/software-GL flags, ComfyUI full auth surface, n8n minimum RAM/CPU, shortmill SSRF
  hardening beyond `src/media/download.ts`, and transitive dependency licenses were **not** fully
  audited (flagged in each card).
- `git ls-remote --tags | Select-Object -Last 5` is lexicographic, not semver. For ComfyUI the
  lexicographic "last" tag was v0.9.2 while the real current semver tag is v0.50.0; both are shown.

## 2. Per-repository evidence cards

### 2.1 MoneyPrinterTurbo — `harry0703/MoneyPrinterTurbo`

| Field | Evidence |
|---|---|
| Pinned HEAD | `main` = `1e44d3ca3a2708ec7c8470c64b3bcb97a14b67ce`, committed **2026-12-25T07:21:56Z**, "feat(webui): refine provider selection and guidance" |
| Release tag | `v1.3.13` = `9cd4b27d170ef039b462db7f1d0fd62b705eb193` (2026-12-15T02:48:25Z, "chore: release v1.3.13"); 80 commits behind HEAD at review time |
| Repo facts | 1 branch (main), 32 tags; archived=false; stars 150811, forks 24377; size ~546,242 KB; created 2024-03-11; language Python |
| License | **MIT** (`LICENSE`, 21 lines: `MIT License` / `Copyright (c) 2024 Harry`); `pyproject.toml`: `license = { text = "MIT" }` |
| Stack | Python >=3.11; package `mpt` 1.3.13 (hatchling); FastAPI app (`app/asgi.py`, router prefix `/api/v1`), Streamlit WebUI, MoviePy renderer, uv lockfile |
| Key deps (`requirements.txt` == `pyproject.toml`) | `moviepy==2.2.1`, `streamlit==1.66.1`, `starlette==1.3.1`, `edge_tts==7.3.1`, `fastapi==0.136.3`, `uvicorn==0.32.1`, `openai==2.24.0`, `faster-whisper==1.1.0`, `av<19`, `imageio-ffmpeg==0.6.0`, `google-genai==2.11.0`, `dashscope==1.20.14`, `azure-cognitiveservices-speech==1.41.1`, `redis==5.2.0`, `litellm==1.103.1`, `pydub==0.25.1`, `khatt[video]==0.4.0`, `PyJWT[crypto]`, `requests==2.33.1`, `python-multipart==0.0.31`, `filelock`, `loguru`, `pyyaml` |
| Resource needs (README-en) | CPU min 4 cores / rec 6–8 / optimal 8+; RAM min 4 GB / rec 8 GB / optimal 16+ GB; GPU "Not required", rec 4+ GB VRAM; Python 3.11+ (3.11 recommended); Dockerfile `python:3.11-slim-trixie`, default build mirrors are mainland-China (`DOCKER_BUILD_MIRROR=china`), release compose pulls `ghcr.io/harry0703/moneyprinterturbo:latest` |
| CPU-only Linux | **Stated as supported** by README ("GPU not required"; cloud LLM/TTS path is CPU/RAM bound). Not benchmarked here. |
| API contract | FastAPI, `/api/v1` (`app/controllers/v1/base.py`: `router.prefix = "/api/v1"`, `dependencies=[Depends(base.verify_token)]`). `v1/video.py`: `POST /videos`, `POST /subtitle`, `POST /audio`, `GET /tasks`, delete/query/material/BGM routes, `GET /stream/{file_path:path}`, `GET /download/{file_path:path}`; `v1/llm.py` adds LLM helper POSTs. Request model bounds: `video_count` 1–5, `video_clip_duration` 1–15, `n_threads` 1–16. No OpenAPI file in repo; FastAPI generates docs at runtime. |
| Queue / state | In-process `InMemoryTaskManager` by default; `RedisTaskManager` only when `app.enable_redis` is true (Redis 5.2.0 dep). Startup recovers interrupted cross-posts and resumes Redis-queued tasks (`app/asgi.py`). |
| Auth / security | Optional static key via `x-api-key` header (`base.verify_token`); empty `api_key` disables auth and logs a warning (default `config.example.toml`: `api_key = ""`, `listen_host = "0.0.0.0"`, `listen_port = 8080`). `/tasks` static files protected by middleware calling the same `verify_token`. CORS defaults to same-origin; `CORS_ALLOWED_ORIGINS` opt-in with browser `Origin` guard. Many third-party providers (Pexels/Pixabay/Coverr/Aigei, LLM/TTS/video vendors) require keys; paid providers require explicit `confirm_*_charge` flags. |
| Integration fit (FastAPI + SQLite + FFmpeg) | Same web stack (FastAPI/Starlette) and similar task semantics, but ~40 service modules, a Streamlit UI, provider-specific SDKs, MoviePy rather than the studio's direct FFmpeg pipeline, and in-memory queue by default. Too heavy to vendor into v0.1. |
| Decision | **Reference only** (architecture/API pattern reference; optional future adapter behind a process boundary). |

### 2.2 shortmill — `AstralunaProject/shortmill`

| Field | Evidence |
|---|---|
| Pinned HEAD | `main` = `5b9cd5aafcfd9dae80747c4451da08a2c6b37a12`, committed **2026-12-20T20:38:02Z**, "Versão 0.1.1"; equals tag `v0.1.1` (`3664500e765aa61a16de8fd8277da3c5d693381b^{}`); earlier tag `v0.1.0` = `54846e59212b1e3b6597c05d1690de835da3f941` |
| Repo facts | 1 branch (main), 3 tags; archived=false; stars **0**, forks 0; created **2026-12-11** (14 days old at review); pushed 2026-12-21; size ~2,840 KB; language TypeScript; package `shortmill` 0.1.1, author "Overwind" |
| License | **MIT** (`LICENSE`: `MIT License` / `Copyright (c) 2026 Overwind` / `Copyright (c) 2025 David Gyori (portions derived from short-video-maker)`). `NOTICE` lists derived parts: short-video-maker (MIT; request/response shapes, caption paging, music catalogue manifest), kokoro-js (Apache-2.0; phonemizer wrapper), misaki (Apache-2.0; espeak→Kokoro phoneme table), Barlow font (OFL-1.1, `assets/fonts/OFL.txt`); ffmpeg and espeak-ng are separate LGPL/GPL programs. |
| Stack | Node >=20.10, ESM TypeScript (tsc build, vitest); Express 5 REST; `@modelcontextprotocol/sdk` MCP server; FFmpeg CLI renderer; `kokoro-js` + `@huggingface/transformers` (ONNX, timestamped Kokoro) for local TTS; `ffmpeg-static` optional dep; Dockerfile `node:22-bookworm-slim` installs `ffmpeg espeak-ng ca-certificates fonts-dejavu-core`, runs as `USER node`, `EXPOSE 3123`, `HEALTHCHECK /health`, `PRELOAD=true` bakes voice model + music |
| Key deps (`package.json`) | `@huggingface/transformers ^3.8.1`, `@modelcontextprotocol/sdk ^1.32.3`, `express ^5.3.0`, `kokoro-js ^1.2.1`, `phonemizer ^1.2.1`, `zod ^4.6.7`; optional `ffmpeg-static ^5.3.0`; dev: typescript 5.9.3, vitest 5.1.2. Repo already has `test/unit/{captions,media-music,tts}.test.ts` and `test/integration/{lifecycle,server}.test.ts` (not executed here). |
| Renderer | `src/render/compose.ts`: FFmpeg `-filter_complex`, `-c:v libx264 -preset veryfast -crf 21 -pix_fmt yuv420p`, scale/crop to orientation, `zoompan` for still images; `src/util/proc.ts` spawns binaries without a shell. README: "ffmpeg in place of Remotion and headless Chrome", "no browser and no Remotion licence". |
| Resource needs (README) | No hard table. "runs comfortably on a small CPU server"; Docker image bakes model/music; npm path downloads ~90 MB voice model on first use (`npx shortmill warmup`); no Chrome. RAM/vCPU numbers **UNVERIFIED**. |
| CPU-only Linux | **Yes by design** (FFmpeg + Kokoro ONNX on CPU; CI runs Ubuntu/Windows/macOS, Node 22, `doctor` with `TTS_PROVIDER=none`). Not benchmarked here. |
| API contract | README "API" table: `POST /api/short-video` → 201 `{videoId}` (400 `{error,message,missingFields}`), `GET /api/short-video/:id/status` (`status: processing\|ready\|failed`, `progress`, `stage`, `error`), `GET /api/short-video/:id` (MP4, HTTP range), `GET /api/short-video/:id/captions.srt`, `DELETE /api/short-video/:id`, `GET /api/short-videos`, `GET /api/voices` (+`/details`), `GET /api/music-tags`, `GET /health`. `src/server/rest.ts` comment: "Paths, verbs and response shapes match short-video-maker". MCP: Streamable HTTP `/mcp` and legacy HTTP+SSE `/mcp/sse`; tools `create-short-video`, `get-video-status`, `list-voices`, `list-music-tags`. |
| Auth / security | Optional `API_KEY`: guards `/api` and `/mcp`; accepts `Authorization: Bearer`, `X-API-Key`, or `?key=` (SSE); compares SHA-256 digests with `crypto.timingSafeEqual`; 401 otherwise. `trust proxy` loopback, `x-powered-by` disabled, JSON body limit 5 MB. Validation via Zod: `scenes` 1–50, `durationMs` max 600000, `paddingBack` 0–60000, `speed` 0.5–2. README claims fixed path traversal on `/api/tmp` and `/api/music`; `src/media/download.ts` enforces 180 s timeout and 1 GiB cap but **no private-IP/SSRF block was observed** while `ALLOW_REMOTE_MEDIA` defaults to `true` (`src/config.ts`) and scene `video`/`image` accept http(s) URLs — treat as an SSRF risk if exposed beyond localhost. Default `HOST` is `0.0.0.0` (`src/config.ts`). |
| Music / asset provenance | Music is **not** in the repo: `src/music/tracks.ts` fetches from `https://raw.githubusercontent.com/gyoridavid/short-video-maker/42b6ab0231f2af93b0631da20dbcbac5f46bfd2b/static/music/` with per-file sha256; source comment: YouTube Audio Library, "free to use … no attribution required". Not downloaded or verified here. |
| Integration fit | Closest architectural match to this studio: CPU-only, FFmpeg + `libx264`, REST job queue with status/progress, optional bearer auth, Docker volume for data. Different runtime (Node/Express) than FastAPI; would run as a separate container/service or be re-implemented in Python. |
| Decision | **Reference only for now; top P1 evaluation candidate** pending a real build/render/licence-maturity test. Maturity risk: 14-day-old repo, 0 stars. |

### 2.3 short-video-maker — `gyoridavid/short-video-maker`

| Field | Evidence |
|---|---|
| Pinned HEAD | `main` = `42b6ab0231f2af93b0631da20dbcbac5f46bfd2b`, committed **2026-12-01T07:50:19Z**, "Update README.md" |
| Repo facts | 1 branch (main), **0 tags**; **archived = true** (README first line: "This repository is archived, feel free to fork it!"); stars 1550, forks 483; created 2025-04-14; size ~444,293 KB; language TypeScript; package `short-video-maker` 1.3.4 |
| License | **MIT** (`LICENSE`: `MIT License` / `Copyright (c) 2025 David Gyori`); `package.json`: `"license": "MIT"` |
| Stack | Node/TypeScript, Express 4 REST, `@modelcontextprotocol/sdk` (MCP), **Remotion 4 renderer (headless Chrome)**, Kokoro TTS (`kokoro-js`), whisper.cpp captions (installed at build time), Pexels footage, React/MUI/Vite web UI |
| Key deps (`package.json`) | `@remotion/{bundler,cli,google-fonts,install-whisper-cpp,renderer,zod-types} ^4.0.286`, `remotion ^4.0.286`, `react ^19.1.0`, `kokoro-js ^1.2.0`, `fluent-ffmpeg ^2.1.3`, `@ffmpeg-installer/ffmpeg ^1.1.0`, `express ^4.18.2`, `@modelcontextprotocol/sdk ^1.9.0`, `zod ^3.24.2`, `axios`, `pino`, `cuid`, MUI 5 |
| Resource needs (README) | "General Requirements": internet, free Pexels key, **≥ 3 GB free RAM (recommend 4 GB)**, **≥ 2 vCPU**, **≥ 5 GB disk**. Supported platforms: Ubuntu 22.04 only; long apt package list incl. `libnss3 libgbm-dev libasound2 …` (Chrome deps); "Windows is **NOT** supported at the moment". Image variants: `latest-tiny` (`tiny.en` whisper, `q4` Kokoro), `latest` (`base.en`, `fp32`), `latest-cuda` (`medium.en` on GPU). Workaround documented: `VIDEO_CACHE_SIZE_IN_BYTES=2097152000` "to overcome OOM errors coming from Remotion with limited resources". |
| CPU-only Linux | **Works on CPU** (that is the tiny/base images), but Remotion/Chrome is the RAM pressure point and upstream itself documents OOM on small servers. |
| API contract | REST on port 3123: `GET /health`, `POST /api/short-video`, `GET /api/short-video/{id}/status`, `GET /api/short-video/{id}`, `GET /api/short-videos`, `DELETE /api/short-video/{id}`, `GET /api/voices`, `GET /api/music-tags`; MCP over SSE. Source: `src/server/server.ts`, `src/server/routers/`. Same contract that shortmill re-implements. |
| Auth / security | README env table lists `PEXELS_API_KEY`, `WHISPER_*`, `PORT`, `KOKORO_MODEL_PRECISION`, `CONCURRENCY`, `VIDEO_CACHE_SIZE_IN_BYTES`; **no shared-secret auth variable was observed in that table — auth support UNVERIFIED** (not grepped in source). Chrome renders untrusted-ish HTML/CSS from templates; whisper.cpp compiled at install time. |
| Music / asset provenance | `static/music/` in this repo is the upstream source shortmill pins by SHA-256 (YouTube Audio Library per shortmill comment). Not downloaded here. |
| Integration fit | Same REST shape the studio could mimic, but Node + Remotion + Chrome + archived status make it unsuitable as a dependency. |
| Decision | **Reject as dependency** (archived, browser renderer, no Windows); keep as **interface reference** because its REST/MCP contract is the de-facto shape shared with shortmill. |

### 2.4 Remotion — `remotion-dev/remotion`

| Field | Evidence |
|---|---|
| Pinned HEAD | `main` = `102dc1c856c172874b7a6028c741f0755d7727e0`, committed **2026-12-25T14:58:41Z**, "Merge pull request #14884 from remotion-dev/codex/media-on-video-frame-time" |
| Release tag | `v4.0.551` = `987c54d6fab4b8e3c35d1b6702a53fe99297d175` (2026-12-21T11:18:06Z); `@remotion/renderer` at pinned HEAD reports version 4.0.551 |
| Repo facts | 579 heads, 1320 tags; archived=false; stars 81469; created 2020-06-23; size ~4,606,354 KB; language TypeScript; monorepo (`remotion-monorepo`, Bun + Turbo, 17,166 files in tree at HEAD) |
| License | **Custom "Remotion License" — not OSI open source**; GitHub spdx `NOASSERTION`, `package.json` `"license": "SEE LICENSE IN LICENSE.md"`. Verbatim (`LICENSE.md`): "Depending on the type of your legal entity, you are granted permission to use Remotion for your project. Individuals and small companies are allowed to use Remotion to create videos for free (even commercial), while a company license is required for for-profit organizations of a certain size." Free License eligibility: "an individual", "a for-profit organization with up to 3 employees", "a non-profit or not-for-profit organization", "evaluating whether Remotion is a good fit". Disallowed: "to copy or modify Remotion code for the purpose of selling, renting, licensing, relicensing, or sublicensing your own derivate of Remotion." Also: "In Remotion 5.0, the license will slightly change." |
| Stack | TypeScript/React compositions; renderer (`@remotion/renderer`) drives **headless Chrome** (`src/browser/BrowserRunner.ts`, `BrowserFetcher.ts`, `get-chrome-download-url.ts` with platforms `linux64`, `linux-arm64`, `mac-x64`, `mac-arm64`, `win64`) and then **FFmpeg** (`src/call-ffmpeg.ts`, `ffmpeg-args.ts`, `prespawn-ffmpeg.ts`), with prebuilt compositor/ffmpeg binaries shipped per platform (`packages/compositor-*/ffmpeg`, `ffprobe`) |
| Public API | Programmatic JS/TS: `bundle`, `selectComposition`, `renderMedia`, `renderStill`, `openBrowser` (exported from `packages/renderer/src/index.ts`); CLI `npx create-video@latest`, `npx remotion render`. **No REST server**; you embed it in Node. |
| Resource needs | Not stated numerically in the pinned README (docs site only). Chrome + Node: RAM-heavy; short-video-maker (2.3) documents Remotion OOM at 2–4 GB. Numeric CPU/RAM/disk: **UNVERIFIED**. |
| CPU-only Linux | **Yes** — headless Chrome can render without a GPU (GPU flag choices not audited → UNVERIFIED), FFmpeg does the encode. Not benchmarked. |
| Security | Renders arbitrary React/web code; bundler executes project code at render time; Chrome needs sandbox flags in containers (`--no-sandbox` implications not audited → UNVERIFIED); downloads a Chrome build on first use (network + disk). |
| Integration fit | Excellent motion-design engine, wrong language for a Python worker, and the license creates a per-entity obligation. Would have to be an optional sidecar (Node) with a licence decision recorded before use. |
| Decision | **Reject for v0.1; P2 optional sidecar only after a written licence determination.** Not vendored, not required. |

### 2.5 n8n — `n8n-io/n8n`

| Field | Evidence |
|---|---|
| Pinned HEAD | `master` = `016154a4823ee08fdef1b15645a889ef2ee80a74`, committed **2026-12-25T12:18:22Z**, "fix(RabbitMQ Node): Pass only queue options and parsed arguments to assertQueue (#41477)" |
| Release tag | `n8n@3.8.0` = `87ad33c6c77738cce7d7cf71e0bb96c503b0d8d9` (2026-12-22T08:05:12Z); docs banner at review time: "Current `stable`: 3.7.6 Current `beta`: 3.8.2" |
| Repo facts | 2546 heads, 2349 tags; archived=false; stars 215513, forks 61996; created 2019-06-22; size ~1,076,791 KB; language TypeScript; monorepo version 3.8.0, `engines.node >=26.0.0`, `pnpm 12.29.0` |
| License | **Sustainable Use License v1.0 — "fair-code", NOT OSI open source.** GitHub spdx `NOASSERTION`; `packages/cli/package.json` `"license": "LicenseRef-n8n-sustainable-use"`. Verbatim (`LICENSE.md`, 88 lines): "Content of branches other than the main branch (i.e. "master") are not licensed."; "Source code files that contain ".ee." in their filename or ".ee" in their dirname are NOT licensed under the Sustainable Use License."; "Content outside of the above mentioned files or restrictions is available under the "Sustainable Use License" as defined below." — Limitations: "You may use or modify the software only for your own internal business purposes or for non-commercial or personal use. You may distribute the software or provide it to others only if you do so free of charge for non-commercial purposes. You may not alter, remove, or obscure any licensing, copyright, or other notices of the licensor in the software." README: "n8n is [fair-code](https://faircode.io) distributed under the [Sustainable Use License] … and [n8n Enterprise License]". |
| Stack | Node 26 / pnpm / Turbo monorepo; backend `packages/cli` (Express, TypeORM, `sqlite3` and `pg` drivers, `bull` queue, `ws`), 180 direct deps in the CLI package; editor UI SPA; official image `docker.n8n.io/n8nio/n8n` |
| Resource needs | Official self-host guide says "for most usage levels, a basic shared CPU plan is enough"; SQLite is the default DB ("There's no separate database service — n8n uses its built-in SQLite database by default"); data + encryption key live in `/home/node/.n8n`; optional sandbox stack "needs at least 4 GB RAM / 2 vCPU". Concrete minimum RAM/CPU for n8n alone: **UNVERIFIED**. |
| CPU-only Linux | **Yes** (pure Node service; no GPU path in the core). |
| Public API | Workflow engine, not a video API: REST/webhook API (`/api/v1`, `/webhook/*`), WebSocket push, MCP client/server nodes. Integration point for this project is the HTTP Request node → `POST /api/v1/jobs` with header auth. |
| Security | Editor is effectively a code-execution/credential store: Code node, custom nodes, `N8N_ENCRYPTION_KEY` protects stored credentials, Assistant sandbox uses privileged Docker-in-Docker (docs: "runs with `privileged: true` and gives weak isolation", "Never publish its ports"). Keep on localhost / SSH tunnel, set an owner account, pin image digest. |
| Integration fit | Fits as an **external scheduler/trigger only**: it must not own render state. Studio API stays authoritative (jobs, idempotency, retries). |
| Decision | **Adopt as optional, externally deployed service** (already in `compose.yaml` under the `automation` profile, localhost-bound). No n8n code is copied, so the Sustainable Use License imposes no redistribution duty here; obligation is to keep notices if the image is redistributed. |

### 2.6 Python MCP SDK — `modelcontextprotocol/python-sdk`

| Field | Evidence |
|---|---|
| Pinned HEAD | `main` = `528341bdd3b0a60b68823050865b18243e6c49ac`, committed **2026-12-23T01:10:12Z**, "docs: redesign the site and replace Zensical with our own generator (#4178)" |
| Releases | GitHub API (newest 5): **v2.4.1** 2026-12-21, v2.4.0 2026-12-18, v2.3.0 2026-10-02, v2.2.0 2026-09-07, v1.30.0 2026-09-07. v1 line is maintenance: `v1.29.0` = `98b7159cb89274964055d2c016e3360a551280d0` (2026-07-28), `v1.30.0` = `8c2fa6eabacde869d75568e33b9d466b58c2f512`. |
| Repo facts | 168 heads, 99 tags; archived=false; stars 25251; created 2024-09-24; size ~23,706 KB; language Python; package name `mcp`, `requires-python >=3.11` |
| License | **MIT** (`LICENSE`: `MIT License` / `Copyright (c) 2024 Anthropic, PBC`); `pyproject.toml`: `license = { text = "MIT" }`, classifier "License :: OSI Approved :: MIT License" |
| Stack / deps | `pyproject.toml`: `dynamic = ["version","dependencies"]`; build backend hatchling + `uv-dynamic-versioning`; optional extras `rich`, `cli` (`typer>=0.16.0`, `python-dotenv>=1.0.0`), `skills` (`pyyaml>=6.0.2`); console script `mcp`. Runtime deps resolved via uv lock (not read in detail → transitive list UNVERIFIED). |
| Public API (v2, HEAD) | `from mcp.server import MCPServer` (`src/mcp/server/__init__.py` exports `MCPServer`, `Server`, `ServerRequestContext`, middleware types); decorators `@mcp.tool()`, `@mcp.resource("greeting://{name}")`; transports stdio, Streamable HTTP, SSE; ASGI mounting into FastAPI/Starlette supported; CLI `uv run mcp run server.py --transport streamable-http`, `mcp dev`. README: v2 "supports the 2026-07-28 protocol version". |
| Public API (v1.29.0, this project's pin) | `src/mcp/server/__init__.py`: `from .fastmcp import FastMCP` → `__all__ = ["Server","FastMCP","NotificationOptions","InitializationOptions"]`. `FastMCP("name")`, `@mcp.tool()`, `mcp.run(transport="stdio")`. |
| Breaking change observed | `src/mcp/server/fastmcp/__init__.py` returns HTTP **200 at v1.29.0** and **404 at HEAD and at v2.0.1**; v2.0.1 exports `MCPServer` from `src/mcp/server/__init__.py`. `automation/mcp_server.py` in this project imports `from mcp.server.fastmcp import FastMCP` and pins `mcp==1.29.0` in `requirements-mcp.txt`, so it is on the supported v1 line but must add an upper bound and migrate to `MCPServer` later. `SECURITY.md` at HEAD: 2.x = current stable; 1.x maintenance ("critical bug fixes and security fixes"); "keep a `<2` upper bound on your `mcp` requirement and follow the migration guide". |
| Resource needs | Negligible (pure Python, stdio subprocess). No GPU, no network unless the server calls one. |
| CPU-only Linux | **Yes** (trivially). |
| Security | stdio adapter runs with the caller's privileges; tool inputs are model-controlled → treat as untrusted data, never as commands; the project's adapter only calls the authenticated REST API. Keep `STUDIO_API_TOKEN` in the environment, not in client config files. |
| Integration fit | Already used (local stdio adapter). Correct shape for this studio: MCP is a thin client of the FastAPI API, not a second pipeline. |
| Decision | **Adopt** (v1 pinned now, migration task recorded). |

### 2.7 ComfyUI — `Comfy-Org/ComfyUI`

| Field | Evidence |
|---|---|
| Pinned HEAD | `master` = `9d14e3326bcb3e7ada2afbd12ec6d19cd92c9935`, committed **2026-12-25T07:59:19Z**, "[Partner Nodes] fix: poll Topaz, HitPaw and HappyWan videos for 4h (#18669)"; `comfyui_version.py` / `pyproject.toml` = **0.50.0** |
| Release tag | `v0.50.0` = `908b255d84823bcd8449ce149bdd1ef3706a6490` (2026-12-22T20:09:13Z). (`git ls-remote --tags \| Select-Object -Last 5` returned v0.9.2 because it sorts lexicographically — not a real "latest".) |
| Repo facts | 790 heads, 247 tags; archived=false; stars 152990, forks 18463; created 2023-01-17; size ~112,778 KB; language Python; `requires-python >=3.10` (README: "Python 3.12 to 3.14 are recommended") |
| License | **GPL-3.0** (GitHub spdx `GPL-3.0`; `LICENSE` = "GNU GENERAL PUBLIC LICENSE / Version 3, 29 June 2007"; `pyproject.toml` `license = { file = "LICENSE" }`). Copyleft: distributing a modified/combined work triggers GPL source obligations. Custom nodes and models have their own licenses. |
| Stack / deps | PyTorch (`torch`, `torchsde`, `torchvision`, `numpy>=1.25.0`, `einops`, `transformers>=4.50.3`, `tokenizers>=0.22.2`, `sentencepiece`, `safetensors>=0.4.2`, `aiohttp`, `yarl`, `pyyaml`, `Pillow`, `scipy`, `psutil`, `alembic`, `SQLAlchemy>=2.0.0`, `av>=17.1.0`, `simpleeval`, `blake3`, `comfyui-frontend-package==1.62.3`, `comfyui-workflow-templates==0.11.145`, plus optional `kornia`, `spandrel`, `pydantic~=2.0`, `PyOpenGL`). README: "torch 2.7 is minimally supported and cu130 or above is required on Nvidia 20 series and above". |
| Resource needs | README: "Can run even the biggest open source models on as low as 4GB vram + 8GB ram … using our state of the art asynchronous weight streaming technology." Model weights are downloaded separately (hundreds of MB to tens of GB per model) → disk UNVERIFIED per model. |
| CPU-only Linux | **Possible but slow**: `comfy/cli_args.py` has `--cpu` ("To use the CPU for everything (slow)"), plus `--lowvram`, `--cpu-vae`, `--reserve-vram`. Video diffusion on CPU was **not** benchmarked → UNVERIFIED whether usable for a demo. |
| Public API | HTTP server (aiohttp) default `--listen 127.0.0.1 --port 8188`; `server.py` routes `/prompt`, `/queue`, `/interrupt`, `/history`, `/history/{prompt_id}`, `/view`, `/upload/image`, `/object_info`, `/system_stats`, `/api/jobs*`; machine-readable `openapi.yaml` at the pinned SHA (5696 lines, `info.title: ComfyUI API`, version 1.0.0, `/api/...` operations incl. `/api/prompt`, `/api/queue`, `/api/history*`, `/api/view`, `/api/jobs`, `/api/assets`). |
| Security | `SECURITY.md`: "ComfyUI is designed to run locally. By default, the server binds to `127.0.0.1` … Anyone with access to the ComfyUI URL is trusted"; "Custom nodes are arbitrary Python code". No first-class auth observed in `server.py` (middleware is CORS/origin/deprecation) → **no auth = UNVERIFIED/assumed none**; must be network-isolated. |
| Integration fit | Only relevant as a **GPU-side generator** behind the studio's job API (submit workflow JSON, poll, fetch output). GPL-3.0 + arbitrary custom nodes + no auth make it a poor default; cannot be bundled with the starter's code. |
| Decision | **Reject for v0.1; P3 optional, isolated GPU host only** (network-isolated, pinned digest, per-node license review). |

### 2.8 Wan2.1 — `Wan-Video/Wan2.1`

| Field | Evidence |
|---|---|
| Pinned HEAD | `main` = `9737cba9c1c3c4d04b33fcad41c111989865d315`, committed **2026-03-05T09:38:07Z**, "Update README with community projects using Wan2.1 (#582)"; repo `pushed_at` 2026-03-05 (no commits since) |
| Repo facts | 2 heads, **0 tags**; archived=false; stars 17804, forks 4347; created 2025-02-25; size ~10,326 KB; language Python; package `wan` 2.1.0, `requires-python >=3.10,<4.0` |
| License | **Apache-2.0** (`LICENSE.txt` = "Apache License / Version 2.0, January 2004"; GitHub spdx `Apache-2.0`; `pyproject.toml` `license = { file = "LICENSE.txt" }`). README "License Agreement": models licensed Apache 2.0, no claim over generated content, user accountable for lawful use. |
| Stack / deps | `requirements.txt` / `pyproject.toml`: `torch>=2.4.0`, `torchvision>=0.19.0`, `opencv-python>=4.9.0.80`, `diffusers>=0.31.0`, `transformers>=4.49.0`, `tokenizers>=0.20.3`, `accelerate>=1.1.1`, **`flash_attn`**, `gradio>=5.0.0`, `numpy>=1.23.5,<2`, `imageio`, `imageio-ffmpeg`, `dashscope`, `easydict`, `ftfy`, `tqdm`; optional `xfuser>=0.4.1` for multi-GPU. |
| Resource needs (README) | "The T2V-1.3B model requires only 8.19 GB VRAM … can generate a 5-second 480P video on an RTX 4090 in about 4 minutes (without optimization)"; OOM relief via `--offload_model True` and `--t5_cpu`; efficiency table ("Total time (s) / peak GPU memory (GB)") is an image (`assets/comp_effic.png`) → numbers not machine-readable. Weight size per model: **UNVERIFIED** (not downloaded). |
| CPU-only Linux | **No (code-level CUDA dependency).** `wan/text2video.py`: `self.device = torch.device(f"cuda:{device_id}")`; `generate.py` calls `torch.cuda.set_device(local_rank)` and NCCL for distributed runs. `--t5_cpu`/`--offload_model` only move work *off* the GPU; they do not enable a CPU-only run. No `--cpu` flag observed. |
| Public API | CLI `python generate.py --task t2v-1.3B --size 832*480 --ckpt_dir ./Wan2.1-T2V-1.3B …`, plus a Gradio demo (`gradio/`). **No REST API** in-repo. |
| Security | Loads pickled/safetensors weights from HF/ModelScope; `flash_attn` builds native code at install; optional `dashscope` prompt extension sends prompts to a third party (`DASH_API_KEY`); Gradio exposure defaults must be checked before any network use. |
| Integration fit | Would need a GPU host, weight storage, and an out-of-process adapter; nothing of it can run on the CPU-first LXC. |
| Decision | **Reject for v0.1; P3 only on a dedicated GPU host** (call out `flash_attn`, 8.19 GB VRAM minimum, and weight licensing/provenance before adoption). |

## 3. Comparison matrix

Scores are this project's judgement (1 = poor fit … 5 = strong fit) for a **CPU-first, single-host,
FastAPI + SQLite + FFmpeg** studio. "Deps weight" is the pinned manifest size/impact, not an install test.

| repo | pinned SHA | license | CPU-only? | renderer | API | deps weight | integration fit (1–5) | decision |
|---|---|---|---|---|---|---|---|---|
| MoneyPrinterTurbo | `1e44d3ca3a2708ec7c8470c64b3bcb97a14b67ce` (v1.3.13 `9cd4b27d…`; HEAD +80 commits) | MIT | Yes (README: GPU not required; 4 cores/4 GB min) | MoviePy 2.2.1 + FFmpeg (imageio-ffmpeg) | FastAPI `/api/v1` REST, optional `x-api-key` | Heavy: ~26 pinned top-level incl. Streamlit, faster-whisper, litellm, provider SDKs; Redis optional | 2 | Reference only |
| shortmill | `5b9cd5aafcfd9dae80747c4451da08a2c6b37a12` (== v0.1.1) | MIT (+NOTICE: derived MIT/Apache-2.0/OFL parts) | Yes (FFmpeg + Kokoro ONNX CPU; no Chrome) | FFmpeg `libx264 -preset veryfast -crf 21` | Express REST `/api/short-video…` + MCP `/mcp`, `/mcp/sse`; optional bearer key | Medium: 6 runtime deps, Node 20.10+, ~90 MB voice model | 4 | Reference only now; P1 evaluate (new repo, 0 stars) |
| short-video-maker | `42b6ab0231f2af93b0631da20dbcbac5f46bfd2b` (**archived**) | MIT | Yes but RAM-hungry (≥3–4 GB RAM, 2 vCPU, 5 GB disk; Ubuntu 22.04 only) | Remotion 4 + headless Chrome, then FFmpeg | Express REST (same shape as shortmill) + MCP SSE | Heavy: Remotion suite, React 19, MUI, whisper.cpp, kokoro-js | 2 | Reject as dependency; interface reference |
| Remotion | `102dc1c856c172874b7a6028c741f0755d7727e0` (v4.0.551 `987c54d6…`) | Custom Remotion License (free ≤3 employees / individual; NOT OSI) | Yes (headless Chrome + FFmpeg; GL flags UNVERIFIED) | Headless Chrome frames → FFmpeg (bundled compositor/ffmpeg binaries) | JS library (`bundle`, `selectComposition`, `renderMedia`) — no REST | Heavy: Node monorepo, Chrome download, ~4.6 GB repo | 2 | Reject v0.1; P2 sidecar after licence determination |
| n8n | `016154a4823ee08fdef1b15645a889ef2ee80a74` (`n8n@3.8.0` `87ad33c6…`) | Sustainable Use License v1.0 (fair-code, NOT OSI) | Yes (Node 26 service, SQLite default) | n/a (workflow engine) | REST `/api/v1`, webhooks, MCP nodes | Very heavy: 180 CLI deps, Node 26, pnpm monorepo | 4 (as external scheduler) | Adopt as optional external service |
| python-sdk (MCP) | `528341bdd3b0a60b68823050865b18243e6c49ac` (v2.4.1 released 2026-12-21) | MIT | Yes | n/a | MCP stdio / Streamable HTTP / SSE; FastAPI ASGI mount | Light: pure Python ≥3.11, extras `cli`/`rich` | 5 (as agent adapter) | Adopt (v1 `FastMCP` pinned; migrate to `MCPServer`) |
| ComfyUI | `9d14e3326bcb3e7ada2afbd12ec6d19cd92c9935` (v0.50.0 `908b255d…`) | GPL-3.0 | Technically yes (`--cpu`, "slow"); video on CPU UNVERIFIED | Diffusion graph → images/frames; needs external FFmpeg/VideoHelper for MP4 | aiohttp HTTP + `openapi.yaml`; default 127.0.0.1:8188, no auth observed | Very heavy: PyTorch/CUDA stack, frontend package, per-model weights | 1 (for CPU-first) | Reject v0.1; P3 isolated GPU only |
| Wan2.1 | `9737cba9c1c3c4d04b33fcad41c111989865d315` (last commit 2026-03-05) | Apache-2.0 | **No** — hard-coded `cuda:{device_id}`, NCCL; `--t5_cpu` is not a CPU mode | Native PyTorch diffusion (DiT) → frames; Gradio/CLI | CLI + Gradio; no REST | Very heavy: torch, diffusers, `flash_attn`, weights; 8.19 GB VRAM (1.3B) | 1 | Reject v0.1; P3 GPU host only |

## 4. Decisions (ADR-style)

### ADR-001 — Adopt: FFmpeg as the only v0.1 renderer (status: accepted, already implemented)
- **Context:** the studio must produce a real MP4 on a CPU-only LXC with no paid API.
- **Decision:** keep `studio/render.py` on FFmpeg `libx264` + `aac`, with `-threads`/`-filter_threads` control, and verify output with `ffprobe` (per AGENTS.md and docs/TEST_REPORT.md).
- **Evidence:** shortmill (`src/render/compose.ts`) and MoneyPrinterTurbo both end in FFmpeg/libx264; shortmill shows the CPU-first path without Chrome. Remotion also delegates the encode to FFmpeg.
- **License consequence:** FFmpeg is an external executable, LGPL/GPL depending on build; a Debian build with libx264 is GPL. Keep it as a separate process, ship no FFmpeg binary in this repo, document the actual configure flags and notices (already in docs/THIRD_PARTY.md).

### ADR-002 — Adopt: MCP Python SDK v1 (`mcp==1.29.0`) for the local stdio adapter (status: accepted)
- **Context:** `automation/mcp_server.py` uses `from mcp.server.fastmcp import FastMCP`.
- **Evidence:** MIT; `src/mcp/server/fastmcp/__init__.py` exists at v1.29.0 (HTTP 200) and is gone at HEAD and v2.0.1 (404); v2 exports `MCPServer`. Upstream `SECURITY.md` says 1.x is maintenance and advises a `<2` upper bound.
- **Decision:** keep `mcp==1.29.0` for v0.1, change the pin to `mcp>=1.29,<2`, and schedule a `FastMCP` → `MCPServer` migration (see Open items).
- **License consequence:** none beyond keeping the MIT notice if source is copied (it is not; installed as a dependency).

### ADR-003 — Adopt: n8n as an optional, externally deployed scheduler (status: accepted)
- **Evidence:** Sustainable Use License v1.0, not OSI; internal/non-commercial personal use is permitted; `.ee.` files and non-master branches are not licensed. Core is a Node service; SQLite is the default DB.
- **Decision:** n8n stays in `compose.yaml` under the `automation` profile, bound to `127.0.0.1`, inactive workflow, header-auth to the studio API. n8n never owns render state; the FastAPI API + SQLite queue remain authoritative (idempotency, atomic claims, retries stay server-side per AGENTS.md).
- **License consequence:** no n8n code is copied or redistributed → no copyleft/notice duty for this repo beyond attribution. If the image is ever redistributed or the studio is sold/hosted for others, re-check the Sustainable Use License first (it restricts non-internal, paid distribution).

### ADR-004 — Reference only: MoneyPrinterTurbo (status: accepted)
- **Why reference:** MIT and CPU-capable, and its `/api/v1` FastAPI shape, task model (`POST /videos` → task → `/tasks` → `/download`) and `x-api-key` pattern are good design inputs. But it carries Streamlit, MoviePy, faster-whisper, litellm and dozens of provider SDKs, defaults to `listen_host = "0.0.0.0"` with auth off, and its queue is in-memory unless Redis is enabled — none of which we want to inherit.
- **Decision:** no code copied; borrow concepts only. Any future adapter calls it as a separate service.
- **License consequence:** MIT permits copying with notice; we choose not to, so no notice duty arises. Third-party provider terms (Pexels/Pixabay, LLM/TTS/video vendors) are separate and must be reviewed per provider.

### ADR-005 — Reference only, evaluate later: shortmill (status: proposed P1)
- **Why:** closest match to the target (CPU-only, FFmpeg-only, REST job status/progress, optional bearer auth with timing-safe compare, Docker volume, `USER node`, healthcheck) and it re-implements the short-video-maker contract. Blockers for adoption: different runtime (Node/Express vs FastAPI), **14-day-old repo with 0 stars**, default `HOST=0.0.0.0`, `ALLOW_REMOTE_MEDIA=true` with no observed private-IP/SSRF guard, and music fetched from a third-party raw URL at render time.
- **Decision:** treat as an interface reference (statuses, SRT output, config names) and a candidate for a later sidecar service. Do not vendor, do not download its music/model assets.
- **License consequence:** MIT (with `NOTICE` covering MIT/Apache-2.0/OFL-derived parts). If any file is ever copied, reproduce `LICENSE` + `NOTICE` and keep the OFL font notice; do not import its YouTube-Audio-Library music without provenance review.

### ADR-006 — Reject: short-video-maker as a dependency (status: accepted)
- **Why:** archived upstream (README line 1), Remotion + headless Chrome (RAM pressure, upstream documents OOM workaround), Ubuntu-22.04-only, Windows explicitly unsupported, no shared-secret auth variable observed in the documented env table.
- **Decision:** reject; keep only as the reference for the shared REST/MCP contract.
- **License consequence:** MIT, but the Remotion dependency it pulls has its own non-OSI licence — a second reason not to adopt.

### ADR-007 — Reject for v0.1 / P2 optional sidecar: Remotion (status: accepted)
- **Why:** the licence is a per-entity grant ("for-profit organization with up to 3 employees" is the free tier; otherwise a Company License), explicitly not OSI, and "In Remotion 5.0, the license will slightly change". It is also a Node/Chrome toolchain next to a Python worker.
- **Decision:** no Remotion dependency, no Remotion template copied, no `@remotion/*` package added. If motion design is needed later, run it as an optional Node sidecar **after** a written eligibility determination for the operating entity.
- **License consequence:** do not copy or adapt Remotion code into this repo; a Company License would be required if eligibility fails.

### ADR-008 — Reject for v0.1 / P3 GPU only: ComfyUI and Wan2.1 (status: accepted)
- **ComfyUI:** GPL-3.0 (copyleft), arbitrary custom nodes = arbitrary Python, no auth observed, defaults to localhost only, weights fetched separately. Useful as an isolated GPU generator behind the job API; cannot be bundled.
- **Wan2.1:** Apache-2.0 (permissive) but code-level CUDA requirement (`torch.device(f"cuda:{device_id}")`, NCCL), `flash_attn` native build, 8.19 GB VRAM for the 1.3B model, no REST API, no commits since 2026-03-05.
- **Decision:** neither is installed or downloaded. Both are P3, GPU-host-only, behind a network boundary and a cost/VRAM cap, with per-model licence and weight-provenance review.
- **License consequence:** ComfyUI GPL-3.0 obligations apply to any distributed combination — keep it a separate container/service, never link it into studio code. Wan2.1 Apache-2.0 requires NOTICE/attribution for redistributed code and separate review of each weight repository.

### ADR-009 — Never claim native generative video from HAROUTER (status: standing constraint)
- Evidence collected here does not change this: none of the reviewed repos turns a chat/completions endpoint into a video model. The current adapter remains chat/completions-only until a supported endpoint is tested successfully (AGENTS.md).

## 5. Open items / what still needs a real build test

Nothing below is claimed as done. Each item needs a separate, authorised run with recorded evidence
(PASS/FAIL/BLOCKED), and must not touch production data or the live LXC without approval.

| # | Item | Why it is still open | Suggested gate |
|---|---|---|---|
| 1 | Docker build + Compose runtime of **this** studio | Docker CLI absent in the test host (docs/TEST_REPORT.md: BLOCKED) | `docker compose build` + `up` + smoke, then `ffprobe` the artifact |
| 2 | eSpeak NG ID/EN speech | Executable absent in test host (BLOCKED); Dockerfile installs it | Render one narrated MP4, `ffprobe` audio + duration |
| 3 | n8n real import + schedule | JSON only so far; no running n8n | Import `automation/n8n-daily-video.json` into a pinned `docker.n8n.io/n8nio/n8n` digest, run one manual trigger, confirm 202 + 409 idempotency |
| 4 | MCP SDK v1 → v2 migration | `FastMCP` is gone at v2 (`404` at HEAD/v2.0.1); pin is `mcp==1.29.0` | Add `mcp>=1.29,<2`, then port `automation/mcp_server.py` to `mcp.server.MCPServer` and re-run the stdio client test |
| 5 | MoneyPrinterTurbo build (if an adapter is ever wanted) | Never installed; 80 commits behind `v1.3.13` | Clone pinned SHA in temp dir, `uv sync --frozen`, run its tests, then one CPU render with cloud LLM disabled |
| 6 | shortmill build + CPU benchmark | Node app, 14 days old, 0 stars; no render was executed | `docker run` pinned digest, one 3-scene render, measure wall time/RAM/disk; inspect `libx264` output with `ffprobe` |
| 7 | shortmill SSRF/`ALLOW_REMOTE_MEDIA` review | `ALLOW_REMOTE_MEDIA` defaults true, no private-IP block observed | Read `src/media/sources.ts` + `src/media/download.ts` fully; if used, set `ALLOW_REMOTE_MEDIA=false` and keep on localhost |
| 8 | Remotion licence determination | Free tier depends on entity size (≤3 employees); licence changes in 5.0 | Written decision by the operator before any `@remotion/*` install |
| 9 | ComfyUI auth surface + custom-node policy | No auth observed; custom nodes are arbitrary Python; GPL-3.0 | Only on an isolated GPU host, pinned digest, no custom nodes, firewall to the studio only |
| 10 | Wan2.1 GPU feasibility | Code is CUDA-only; 8.19 GB VRAM claim not reproduced; no commits since 2026-03-05 | On a GPU host only: one `t2v-1.3B` 480P clip, record wall time/peak VRAM, check weight licences |
| 11 | Transitive dependency licences and clean reinstall | Only top-level pins were read | `pip install -r requirements.txt` in a clean venv + licence inventory (`pip-licenses`); same for `package.json` if Node is added |
| 12 | shortmill music provenance | Tracks come from YouTube Audio Library per an upstream code comment, fetched at render time | Do not ship; if ever used, verify per-track licence and pin SHA-256 (shortmill already does) |
| 13 | HAROUTER live call | No key, no paid request made | One small job with a real key in `.env`, verify strict JSON schema acceptance and quota behaviour |




