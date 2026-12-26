# Hau AI Video Studio

**v1.0.0-rc3** (application code `1.0.0-rc2`) — a self-hosted, CPU-first video
production studio for short vertical and landscape videos. It runs on one Linux
box with Docker, needs no GPU, and works fully offline.

It produces **AI-assisted motion graphics**: a storyboard is turned into animated
typographic cards, optionally narrated by a local speech engine, with subtitles,
composited and encoded by FFmpeg.

> **It does not generate video with an AI model.** There is no text-to-video
> model in this project, and the code never claims one. Three capabilities are
> kept deliberately separate:
>
> | Class | Status |
> |---|---|
> | AI-assisted motion graphics | **Available** |
> | Licensed asset composition (uploaded media) | **Available, upload-only** |
> | Native generative video | **Unavailable** — no verified provider |
>
> HAROUTER is used only for **storyboard text** through its chat-completions
> endpoint. No image, audio or video generation has been verified on it.

---

## What it does

- **Storyboards you can edit.** Generate a storyboard, edit any scene, approve a
  version, then render it. Versions are immutable, so an approval always refers
  to exact content.
- **Seven content templates.** Educational explainer, documentary, faceless
  short, tech news, product showcase, data visualisation and cinematic. A
  template is behaviour — geometry, motion, grade, intro/outro — not just a
  palette, and each sets a default aspect, theme and transition.
- **Five themes, four transitions, four caption modes.** Portrait, landscape and
  square; 720p or 1080p; 24 fps; H.264 + AAC.
- **Local voice-over.** Piper, espeak-ng, Windows SAPI or macOS `say`, chosen
  automatically. No cloud TTS, no API key, no per-word cost. Preview any line
  from the UI and see the measured duration before you commit.
- **Subtitles in three formats.** SRT, VTT and burn-in ASS that agree line for
  line, with a contrast floor enforced in code so captions stay legible on every
  theme.
- **An asset library with provenance.** Every upload needs a licence
  declaration; the SHA-256 and dimensions are recorded.
- **A real queue.** SQLite WAL, atomic claims, lease recovery, attempt
  isolation, idempotency, cancellation and retry.
- **Quality control on every render.** Twelve checks including codec,
  dimensions, A/V drift, black frames and loudness. A render that fails QC fails
  the job.
- **Automation.** Six importable n8n workflows and a 14-tool MCP server, both
  ordinary API clients that cannot bypass validation.

---

## What it looks like

Six real samples ship in [`examples/`](examples/), rendered inside the release
container and verified with `ffprobe`. Each has a storyboard, a QC report, an
`ffprobe` summary, SRT/VTT/ASS subtitles and extracted frames.

| File | Template | Frame | Length |
|---|---|---|---|
| `educational-id.mp4` | Educational explainer | 720×1280 | 19.05 s |
| `educational-en.mp4` | Educational explainer | 1920×1080 | 18.05 s |
| `faceless-short.mp4` | Faceless short | 720×1280 | 18.04 s |
| `product-showcase.mp4` | Product showcase | 720×1280 | 18.05 s |
| `motion-graphics.mp4` | Data visualisation | 1920×1080 | 18.05 s |
| `landscape-1080p.mp4` | Cinematic | 1920×1080 | 22.87 s |

The narration is eSpeak NG: intelligible and correctly timed, but robotic.
[`docs/VIDEO_QUALITY.md`](docs/VIDEO_QUALITY.md) assesses what these actually
look like, including what does not work yet.

---

## Quick start (Docker)

```bash
sha256sum -c Hau_AI_Video_Studio_v1.0-RC3.zip.sha256   # verify before unzipping
unzip Hau_AI_Video_Studio_v1.0-RC3.zip
cd hau-ai-video-studio

bash scripts/init-env.sh      # generates .env with a random token
bash scripts/preflight.sh     # checks Docker and .env
bash scripts/deploy.sh        # builds and starts api + worker
bash scripts/health-check.sh  # asserts a live worker and a working render toolchain
bash scripts/smoke.sh         # queues a real job and verifies the MP4
```

Open <http://127.0.0.1:8080> and paste `STUDIO_API_TOKEN` from `.env`.

From another machine, tunnel the port rather than exposing it:

```bash
ssh -N -L 8080:127.0.0.1:8080 USER@LXC_IP
```

The default deployment binds to `127.0.0.1` only. See
[`docs/DEPLOYMENT_LXC.md`](docs/DEPLOYMENT_LXC.md).

---

## Quick start (no Docker)

Requires Python 3.11+, FFmpeg on `PATH`, and optionally `espeak-ng`.

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows; use source .venv/bin/activate on Linux
pip install -r requirements.txt

export STUDIO_API_TOKEN=$(python -c "import secrets;print(secrets.token_urlsafe(32))")
python -m uvicorn studio.api:app --port 8080     # terminal 1
python -m studio.worker                          # terminal 2
```

---

## Using it

### From the browser

The studio is a single page with screens for creating videos, watching the
queue, editing storyboards, managing assets, inspecting provider capabilities,
downloading automation files and reading health.

### From the API

```bash
curl -X POST http://127.0.0.1:8080/api/v1/jobs \
  -H "Authorization: Bearer $STUDIO_API_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: my-first-video" \
  -d '{"topic":"Cara belajar SQL dari nol","language":"id","scenes":3,
       "aspect":"9:16","resolution":"720p","voice":"auto","theme":"ocean"}'
```

`202` means a new job. Repeating the same `Idempotency-Key` with the same body
returns `200` and the original job; a different body returns `409`. The full
contract is in [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md).

### From an agent (MCP)

```bash
pip install -r requirements-mcp.txt
export STUDIO_API_URL=http://127.0.0.1:8080 STUDIO_API_TOKEN=...
python automation/mcp_server.py
```

### From n8n

Import the files in `automation/`. All six ship **inactive**; nothing schedules
until you enable it. They read the token from the environment, so no secret is
stored in the workflow.

---

## Configuration

Everything is environment variables, read by `studio/config.py`. Copy
`.env.example` and edit. The values that matter most:

| Variable | Default | Meaning |
|---|---|---|
| `STUDIO_API_TOKEN` | — | **Required.** ≥ 24 characters or the API refuses to start. |
| `STUDIO_READ_TOKEN` | empty | Optional read-only token; 403 on writes. |
| `STUDIO_PORT` | `8080` | Published port, bound to localhost. |
| `STORAGE_LIMIT_MB` | `4096` | Jobs are refused once storage exceeds this. |
| `MAX_PENDING_JOBS` | `15` | Queue depth before `429`. |
| `CAPTION_MODE` | `burn` | `card`, `burn`, `both` or `none`. |
| `FFMPEG_THREADS` | `2` | Match to the worker's CPU limit. |
| `HAROUTER_API_KEY` | empty | Leave empty for a fully offline studio. |
| `HAROUTER_DAILY_CALL_BUDGET` | `200` | Hard daily ceiling on paid calls. |
| `ALLOW_REMOTE_ASSETS` | `false` | Remote import. The SSRF/DNS-rebinding guard is applied, but uploads remain the safer path. |

A v0.1 database upgrades in place on first start; see
[`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md).

---

## Measured performance

Real renders in the release container, worker limited to 2 CPUs:

| Content | Video length | Wall time |
|---|---|---|
| Portrait 720p, 2 scenes | 12.0 s | 8.3 s |
| Landscape 1080p, 2 scenes | 12.0 s | 14.3 s |
| Portrait 720p, 6 scenes | 36.0 s | 17.4 s |
| Portrait 720p, 1 minute | 60.0 s | 25.4 s |

Roughly 0.36 s of wall time per second of 720p video. Details and stage
breakdowns: [`docs/PERFORMANCE_REPORT.md`](docs/PERFORMANCE_REPORT.md).

---

## Testing

```bash
python -m unittest discover -s tests        # 75 tests
python scripts/validate_workflows.py        # 6/6 workflows
python scripts/smoke.py                     # needs a running stack
python scripts/benchmark.py                 # needs a running stack
python scripts/e2e_ui.py                    # browser E2E, needs API + worker
python scripts/test_mcp.py                  # MCP integration
python scripts/render_templates.py          # renders all 7 templates
python scripts/samples.py --frames 5        # renders the 6 shipped samples
```

Results for this release: 75 unit tests, 34 browser checks, 22 MCP checks, 6/6
samples and 7/7 templates rendered in the release container, 6 n8n workflows
imported and executed. See [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md).

---

## What is not included, and why

- **No native video generation.** No model produces footage. The studio renders
  motion graphics from a storyboard.
- **No stock media or music.** Nothing copyrighted is bundled. Upload your own
  assets with a licence declaration, or keep remote import off.
- **No neural TTS voice model.** Piper is supported but you must supply the ONNX
  model; the container ships espeak-ng, which is intelligible but robotic.
- **No word-level subtitle alignment.** Cues are per scene, timed from measured
  audio length.
- **No built-in TLS.** The service binds to localhost; use an SSH tunnel or put
  a reverse proxy in front.
- **No verified HAROUTER video/image/audio capability.** Only chat completions
  are used, and only for storyboard text.

---

## Documentation

| Document | Contents |
|---|---|
| [`docs/HAU_AI_VIDEO_STUDIO_REQUIREMENTS.md`](docs/HAU_AI_VIDEO_STUDIO_REQUIREMENTS.md) | Requirements, roadmap, acceptance criteria |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Components, pipeline stages, data flow |
| [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md) | Every route, field, error code |
| [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md) | Tables, indexes, migrations, backup |
| [`docs/SECURITY_REVIEW.md`](docs/SECURITY_REVIEW.md) | Threat model, controls, findings |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | Every gate with PASS/FAIL/BLOCKED |
| [`docs/VIDEO_QUALITY.md`](docs/VIDEO_QUALITY.md) | What the output looks like, and its limits |
| [`docs/PERFORMANCE_REPORT.md`](docs/PERFORMANCE_REPORT.md) | Measured render times |
| [`docs/DEPLOYMENT_LXC.md`](docs/DEPLOYMENT_LXC.md) | Deploy on a Linux LXC |
| [`docs/ROLLBACK.md`](docs/ROLLBACK.md) | Restore and rollback procedures |
| [`docs/UPSTREAM_RESEARCH.md`](docs/UPSTREAM_RESEARCH.md) | Upstream projects, pinned revisions |
| [`docs/THIRD_PARTY.md`](docs/THIRD_PARTY.md) | Dependency licences |
| [`docs/RELEASE_READINESS.md`](docs/RELEASE_READINESS.md) | Checklist and blockers |
| [`docs/FINAL_REPORT.md`](docs/FINAL_REPORT.md) | Release report: gates, samples, verdict, RC2 → RC3 delta |

---

## Licensing

Application source was written for this project. Dependencies carry their own
licences — notably FFmpeg with `libx264` is GPL, and n8n uses the Sustainable Use
License. See [`docs/THIRD_PARTY.md`](docs/THIRD_PARTY.md) before redistributing
the image.
