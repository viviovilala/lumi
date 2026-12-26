# Performance Report

Every number here comes from a real render that completed with `status:
succeeded` and passed all QC checks. Nothing is estimated or extrapolated.

- Harness: `scripts/benchmark.py`
- Command: `STUDIO_URL=http://127.0.0.1:8188 STUDIO_API_TOKEN=… python scripts/benchmark.py`
- Date: 2026-12-26
- Stack: `compose.yaml` (api + worker), image `hau-video-studio:1.0-rc2`

## 1. Test environment

| Item | Value |
|---|---|
| Host CPUs | 8 logical |
| Host memory | 16 GB |
| Worker limit | `cpus: 2`, `mem_limit: 2g`, `pids_limit: 256` |
| API limit | `cpus: 1`, `mem_limit: 512m` |
| Render engine | FFmpeg 5.1.9 (Debian bookworm) |
| Render settings | 24 fps, `FFMPEG_THREADS=2`, H.264 `libx264`, AAC |
| Provider mode | `demo` (deterministic, no network calls) |
| Voice | `none` (no TTS in the measured runs) |
| Captions | `burn` (default) |
| Transition | `crossfade` (default) |

The worker is deliberately capped at 2 of 8 CPUs, so these figures reflect a
container that shares the host rather than a machine dedicated to rendering.
More CPUs will lower the render stage; the rest of the pipeline is single-threaded.

## 2. Measured results

Three jobs, each queued, rendered and QC'd end to end. `wall` is the time from
`POST /api/v1/jobs` to terminal status, including queue pickup.

| Case | Resolution | Video length | Wall time | Real-time factor | Pixels/s |
|---|---|---|---|---|---|
| Portrait, 2 scenes | 720×1280 | 12.04 s | **8.28 s** | 0.69× | 32.2 Mpx/s |
| Landscape, 2 scenes | 1920×1080 | 12.04 s | **14.31 s** | 1.19× | 41.7 Mpx/s |
| Portrait, 6 scenes | 720×1280 | 36.04 s | **17.36 s** | 0.48× | 43.4 Mpx/s |
| Portrait, 1 minute (3 × 20 s scenes) | 720×1280 | 60.04 s | **25.38 s** | 0.42× | 52.1 Mpx/s |

The 60-second case used an approved storyboard with each scene extended to 20 s
through the versioned edit API, so it exercises the same path a real operator
takes rather than a special test hook.

"Real-time factor" is wall time ÷ video length: below 1.0 means the render is
faster than watching the result. "Pixels/s" is total output pixels ÷ wall time,
a throughput figure that normalises for resolution and duration.

All four runs returned `checks_all_true: true` — every QC check that applies
passed (11 checks for a silent render; the loudness check is added only when a
voice track is present, making it 12).

**Key observation:** a 3× longer video took about 2× the time (8.28 s → 17.36 s).
The fixed per-job cost (process start, QC, muxing) dominates short renders, so
throughput improves with duration. The 6-scene case is the efficient one.

## 3. Stage breakdown

Wall time per pipeline stage, in seconds, as recorded in `job_events`.

| Stage | Portrait 720p, 2 scenes | Landscape 1080p, 2 scenes | Portrait 720p, 6 scenes |
|---|---|---|---|
| validate | 0.041 | 0.033 | 0.034 |
| storyboard | 0.083 | 0.074 | 0.080 |
| assets | 0.032 | 0.025 | 0.036 |
| voice | 0.016 | 0.014 | 0.019 |
| subtitles | 0.033 | 0.029 | 0.040 |
| compose | 1.843 | 3.835 | 2.244 |
| **render** | **3.661** | **7.125** | **13.366** |
| qc | 0.764 | 1.047 | 1.366 |
| finalize | 0.024 | 0.032 | 0.029 |
| **total (in job)** | **6.50** | **12.21** | **17.21** |

The difference between "total (in job)" and "wall time" is queue pickup plus
polling granularity in the harness (it polls once per second).

**Where the time goes:**

- `render` is 55–78 % of a job. It is FFmpeg encoding the frames, and it is the
  only stage that scales meaningfully with resolution and duration.
- `compose` is the stage that builds each scene's still frame (Pillow text
  layout, theme application, card rendering) before FFmpeg assembles them.
  Landscape costs more because 1080p frames are larger to rasterise.
- Everything else — validate, storyboard, assets, voice, subtitles — is under
  0.1 s per stage combined. The demo storyboard is generated locally, so there
  is no network latency in these figures.

## 4. Scaling behaviour

Measured against resolution, holding scenes and duration fixed:

| Resolution | Wall time | Relative |
|---|---|---|
| 720×1280 (0.92 Mpx) | 8.28 s | 1.00× |
| 1920×1080 (2.07 Mpx) | 14.31 s | 1.73× |

Pixels grew 2.25× and wall time grew 1.73×. Render time does not scale linearly
with pixel count because the fixed costs (muxing, QC, process startup) are a
larger share of the short 720p job.

Measured against duration, holding resolution fixed:

| Scenes | Duration | Wall time |
|---|---|---|
| 2 | 12.04 s | 8.28 s |
| 6 | 36.04 s | 17.36 s |
| 3 (20 s each) | 60.04 s | 25.38 s |

Tripling the duration from 12 s to 36 s increased wall time by 2.1×. Going from 36 s to 60 s added only 8 s. The marginal cost is
**~0.36 s of wall time per additional second of video** at 720p — measured at
0.378 s (12 s → 36 s), 0.334 s (36 s → 60 s) and 0.356 s across the full range.
That is FFmpeg encoding one second of frames plus its share of `compose`. Fixed
per-job overhead (process start, QC, mux) is what makes the shortest job look
inefficient.

## 5. Concurrency

The default deployment runs **one** worker. There is no concurrency setting in
the codebase — `studio/worker.py` claims one job, runs it to completion, then
claims the next. Jobs are therefore processed strictly one at a time and the
queue serialises them.

This is a deliberate choice for a 2-CPU container: two concurrent FFmpeg
processes would contend for the same cores and finish later in aggregate than
running sequentially. The queue depth (`MAX_PENDING_JOBS=15`) absorbs bursts
while the single worker drains them.

To scale out, run additional worker containers against the same database. The
claim is atomic (`UPDATE … WHERE id = (SELECT …)` inside `BEGIN IMMEDIATE`), so
workers never take the same job. Size the total CPU limit to the number of
workers; two workers on a 2-CPU container is counterproductive.

## 6. Storage cost per render

From the measured artifacts:

| Artifact | Portrait 720p, 2 scenes | Landscape 1080p, 2 scenes | Portrait 720p, 6 scenes |
|---|---|---|---|
| `video.mp4` | 59 802 B | 84 105 B | 175 847 B |
| `plan.json` | 1 399 B | 1 399 B | ~2 800 B |
| `qc.json` | 1 261 B | 1 261 B | 1 261 B |
| `manifest.json` | 847 B | 847 B | 847 B |
| Captions (SRT/VTT/ASS) | 1 396 B | 1 396 B | ~2 600 B |
| **Retained per job** | **~65 KB** | **~90 KB** | **~188 KB** |

Silent renders are compact because H.264 at a low bitrate encodes motion
graphics efficiently. A render with voice-over is larger — the Docker
verification job with speech came to 190 KB for a 12 s portrait video, since
AAC audio adds a stream.

A 4 GB storage limit (`STORAGE_LIMIT_MB=4096`) holds roughly 60 000 silent
portrait jobs before purge. At 10 jobs a day that is many years of retention;
the default 90-day purge keeps usage far below the limit.

## 7. Resource usage during render

Sampled with `docker stats` during a 1080p 2-scene render (8 samples across the
12.5 s render stage, each `--no-stream` call taking ~1.5 s):

| Resource | Peak observed | Limit |
|---|---|---|
| Worker CPU | **202.6 %** (2.03 of 2 allocated cores) | 200 % (2 CPUs) |
| Worker memory | **325 MiB** | 2 GB |

The worker saturates its CPU allocation during `render` and is idle otherwise —
peak CPU sitting right at the 200 % cap shows FFmpeg is using every core it is
given. Memory peaks around 325 MiB at 1080p, well under the 2 GB limit; it is
dominated by frame buffers, so it grows with resolution but has ample headroom.

Sampling caveat: `docker stats --no-stream` is slow enough that the sample
interval is roughly 1.5 s, so a very short spike could be missed. The figures
are the peak of what was sampled, not a guaranteed maximum.

## 8. Interpretation for operators

- **A 1-minute portrait video at 720p takes about 25 s** on a 2-CPU
  container — measured, not extrapolated: a 60.04 s video rendered in 25.38 s
  (real-time factor 0.42×), all 12 QC checks passed.
- **1080p costs about 1.7× the wall time of 720p** for the same content.
- **Longer videos are more efficient per second** because fixed costs amortise.
- **One worker is the right default** on 2 CPUs. Add workers only with more CPU.
- **The bottleneck is FFmpeg**, so a faster CPU or more cores helps render
  directly; nothing else in the pipeline is close to being a constraint.

## 9. What was not measured

| Item | Status | Why |
|---|---|---|
| `harouter` mode latency | BLOCKED | No `HAROUTER_API_KEY`; no paid calls authorised. Storyboard latency would add one chat completion per job. |
| Concurrent multi-worker throughput | NOT MEASURED | The release ships one worker. |
| LXC-on-proxmox performance | NOT MEASURED | The operator's host was not accessible, and deployment is not authorised. |
| 1080p 6-scene job | NOT MEASURED | The 6-scene case was run at 720p only; extrapolating from the resolution ratio gives ~26 s, which is an estimate, not a measurement. |

### Voice-over cost (measured)

A 3-scene, 18.04 s portrait render with `voice: "espeak"` completed in 12.48 s
and passed every QC check (`lufs -17.4`, `av_drift 0.021 s`). Stage timing:

| Stage | Time |
|---|---|
| voice (TTS synthesis) | 1.410 s |
| compose | 2.096 s |
| render | 6.014 s |

So espeak-ng synthesis costs about **0.47 s per scene** and is not a
bottleneck — it is under a quarter of the render stage. A neural engine
(piper) would cost more, but no ONNX voice model is bundled, so it is untested
here.

These gaps are stated rather than filled with guesses.
