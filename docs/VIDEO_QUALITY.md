# Video quality: what the studio actually produces

This document separates two questions that are easy to confuse:

1. **Technical QC** — is the file a valid, correctly timed, loudness-compliant
   H.264/AAC MP4? This is measured automatically.
2. **Cinematic quality** — does it look and sound like something a viewer would
   watch? This is a human judgement, and this document records that judgement
   honestly rather than dressing it up as a number.

Every sample described here was rendered **inside the release container**
(`hau-video-studio:1.0-rc2`, FFmpeg 5.1.9-0+deb12u1), not on a Windows host.
Host rendering was deliberately avoided: Windows SAPI does not honour the
`language` parameter, so an Indonesian sample rendered on the host would not
represent the product. The container ships eSpeak NG with an Indonesian voice.

Reproduce with:

```bash
docker run --rm -e STUDIO_API_TOKEN -e STUDIO_DATA=/data \
  -e TTS_ENGINE=espeak -e RENDER_FPS=24 \
  -v "$PWD/out:/samples" -v "$PWD/scripts:/scripts:ro" -w /app \
  --entrypoint python hau-video-studio:1.0-rc2 \
  /scripts/samples.py --out /samples --frames 5
```

---

## 1. The seven templates

A template is **behaviour**, not a colour palette. Two templates can share a
theme and still produce structurally different videos.

| Template | Structure | Distinctive behaviour |
|---|---|---|
| Educational explainer | 4–5 scenes, numbered flow | Wide left/right spread, progress rail |
| Documentary | 4 scenes, slow pace | Letterbox bars, long holds, muted grade |
| Faceless short | 3–4 scenes, fast | Full-bleed type, bold reveal, no body copy |
| Tech news | 4 scenes | Kicker bar, ticker strip, headline-first |
| Product showcase | 3–4 scenes | Asset-driven, lower thirds, detail crops |
| Data visualisation | 4 scenes | Real bar chart drawn from `Scene.data` |
| Cinematic | 4 scenes | 2.39:1 letterbox, vignette, film grain, warm grade |

Each template also carries `default_aspect`, a default theme and a default
transition, so choosing a template configures the whole look rather than just
one control.

All seven render and pass QC on the host (`scripts/render_templates.py`, 7/7).
The six shipped samples cover six of the seven; `technews` is exercised by the
template harness but has no shipped sample.

---

## 2. Measured technical results (six shipped samples)

| Sample | Template | Frame | Duration | Size | Audio | QC |
|---|---|---|---|---|---|---|
| `educational-id` | Educational explainer | 720×1280 | 19.05 s | 441 KB | espeak, −17.3 LUFS | 12/12 |
| `educational-en` | Educational explainer | 1920×1080 | 18.05 s | 576 KB | espeak, −17.0 LUFS | 12/12 |
| `faceless-short` | Faceless short | 720×1280 | 18.04 s | 243 KB | espeak, −16.9 LUFS | 12/12 |
| `product-showcase` | Product showcase | 720×1280 | 18.05 s | 428 KB | espeak, −17.2 LUFS | 12/12 |
| `motion-graphics` | Data visualisation | 1920×1080 | 18.05 s | 320 KB | espeak, −17.1 LUFS | 12/12 |
| `landscape-1080p` | Cinematic | 1920×1080 | 22.87 s | 1894 KB | espeak, −17.6 LUFS | 12/12 |

The twelve QC checks are: `has_video`, `has_audio`, `h264`, `aac`, `dimensions`,
`duration`, `fps`, `pix_fmt`, `non_empty`, `av_sync`, `black_frames`,
`loudness`.

`ffprobe` confirms for every file: H.264 High profile, `yuv420p`, 24 fps, AAC
48 kHz mono, `+faststart`.

**Technical quality: PASS.** That is a statement about validity, not beauty.

---

## 3. Cinematic quality: an honest assessment

Frames were extracted from each sample and inspected visually. The following
are real limitations, not caveats to be waved away.

### What works

- **Typography is the design.** Cards are procedurally generated with real
  layout logic — measured text blocks, safe areas, adaptive font sizing — so
  long copy shrinks instead of overflowing.
- **Motion is restrained and consistent.** Ken Burns zoom alternates in/out per
  scene, and transitions are real FFmpeg `xfade` operations with named curves.
- **The cinematic template looks intentional.** 2.39:1 letterboxing, a warm
  grade, vignette and film grain together read as a deliberate aesthetic rather
  than an accident.
- **Lower thirds are composable.** Headings and supporting copy sit on a scrim
  panel with an accent rail, and they do not collide with burned subtitles.

### What does not work yet

- **The voice is robotic.** eSpeak NG is intelligible and correctly timed, but
  it is unmistakably synthetic. It is not a substitute for a neural voice. This
  is disclosed in the UI, the API and this document.
- **No word-level subtitle timing.** Cues are derived from *measured scene
  duration* and split on sentence boundaries. They are not forced-aligned to
  phonemes, so a cue can start slightly before or after the spoken word. The
  sidecars and the QC report both say so.
- **Illustrations are geometric, not photographic.** The product showcase uses
  drawn stand-ins. They demonstrate the asset pipeline and the lower-third
  composition, not art direction.
- **No music.** The only audio is narration. There is no ducking, no bed, no
  sound design.
- **No real footage.** Without uploaded assets every scene is a card. The studio
  composes; it does not generate imagery.
- **The data is illustrative.** The chart in `motion-graphics` is explicitly
  labelled "illustrative split, not measured data" on screen. The demo planner
  never invents statistics, and the QC report labels demo output as
  non-factual scaffolding.

### The honest summary

This is a **competent motion-graphics compositor with a robotic narrator**. It
is genuinely useful for explainers, internal updates, social cut-downs and
storyboard previews. It is **not** a replacement for a human editor, a neural
TTS voice or generative video, and it does not claim to be.

---

## 4. Defects found by inspecting frames

Technical QC passed while these were broken, which is exactly why frames were
inspected by eye. Each was fixed and, where possible, covered by a regression
test.

| Defect | Symptom | Fix |
|---|---|---|
| Grain crushed frames | Letterboxed templates failed `black_frames`; mid-grey rendered ~0 instead of ~132 | `ImageChops.add` offset replaced with per-pixel clamping |
| `fill=*_rgb(...)` syntax error | `cinema.py` failed to import | Unpack the colour tuple |
| Vignette was flat | No falloff inside 55 % of the radius | Rebuilt the radial ramp |
| Bars overlapped burned captions | Chart labels sat under subtitles | `caption_reserve` of 14 % |
| Empty portrait middle band | Short headings left a hole | Spread layout |
| Topic spliced into a verb phrase | "Meet Introducing the Atlas mechanical keyboard" | Topic may only appear as a standalone label; regression test |
| Lower third printed a script direction | "Introduce the subject in one line." on screen | Lower third uses viewer-facing copy |
| Duplicated heading and subtitle | Same sentence printed twice per frame | Body suppressed when captions are burned; masthead suppressed when it repeats the heading |
| `both` mode collision | Card panel and burned subtitle in the same band | `reserve_bottom` keeps the panel clear |
| Burned subtitle re-wrapped | ASS rendered 3 lines while SRT/VTT said 2 | `WrapStyle: 2` makes our breaks authoritative; balanced two-line wrap |
| Short narration at −52 LUFS | `faceless-short` failed the loudness gate | `loudnorm` now measures over a padded window |

The loudness defect is worth spelling out because it was subtle: single-pass
`loudnorm` on a short, high-crest-factor clip measured ≈−22 LUFS with a peak at
0 dBTP and then **attenuated** it to ≈−53 dBFS. Padding the input before
measurement and trimming afterwards gives the correct result (≈−17 LUFS) with
duration preserved. `test_high_crest_narration_is_normalised_not_attenuated`
fails against the old filter chain.

---

## 5. What would actually raise the quality

In order of impact per unit of effort:

1. **A neural voice (Piper with an ONNX voice model).** Biggest single
   improvement. Blocked only by model download authorisation; the engine
   adapter already exists.
2. **Word-level timing.** Requires ASR or a forced aligner. Without it,
   subtitles can never be frame-accurate.
3. **A music bed with ducking.** Cheap to add, large perceptual gain. Must use
   licensed audio — nothing copyrighted is fetched.
4. **A licensed stock adapter.** The interface exists and is off by default; it
   needs a provider decision and credentials.
5. **Native generative video.** Needs a GPU host and a verified provider. The
   adapter exists and reports `available: False`; it is not claimed to work.

None of these are hidden behind a fake "preview". Every control in the UI does
something real, and any capability that is not verified reports itself as
unavailable.
