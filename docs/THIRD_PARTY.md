# Third-party notice / origin

All application source in this project was created for the requested project. No
upstream repository source is bundled. The operator should choose a project
license before any public redistribution.

## Dependencies

| Dependency | Version | License | Note |
|---|---|---|---|
| Python | 3.12.10 | PSF | Runtime base image |
| FastAPI | 0.141.1 | MIT | |
| Uvicorn | 0.52.1 | BSD-3-Clause | |
| Pydantic | 2.13.4 | MIT | |
| HTTPX | 0.28.1 | BSD-3-Clause | Used with `trust_env=False` |
| Pillow | 13.0.0 | HPND | Image decode/encode |
| MCP Python SDK | 1.30.0 | MIT | Optional stdio adapter; pinned `<2` (v2 renames `FastMCP`). Bumped from 1.29.0 to clear five advisories |
| FFmpeg | 5.1.9 (Debian) | LGPL/GPL | See below |
| eSpeak NG | 1.51 (Debian) | GPL-3.0+ | External executable |
| DejaVu fonts | Debian package | Bitstream Vera / public-domain additions | See distro font notices |
| sqlite3 CLI | Debian | Public domain | Backup/restore tooling only |
| tini | Debian | MIT | PID 1 in the container |
| n8n | 3.8.2 (optional) | Sustainable Use License | Separate service, not bundled |

Exact licenses for transitive dependencies should be checked against the pins in
`requirements.txt` and `requirements-mcp.txt` before redistribution.

### FFmpeg licensing

Debian's FFmpeg includes `libx264`, which is a **GPL** component. Redistributing
an image that contains this FFmpeg build carries GPL obligations for FFmpeg. The
application code itself is separate, but if you distribute the image you must
meet FFmpeg's terms. See <https://ffmpeg.org/legal.html>. If GPL distribution is
unacceptable, rebuild FFmpeg without `libx264` and switch the encoder, accepting
a quality/bitrate change.

### n8n licensing

n8n is an optional official service under the Sustainable Use License. Review
<https://github.com/n8n-io/n8n/blob/master/LICENSE.md> and the license FAQ for
your intended use before enabling it.

## Example media

The six shipped samples in `examples/` were rendered **inside the release
container** (`hau-video-studio:1.0-rc2`) by `scripts/samples.py`, using FFmpeg
5.1.9 and the eSpeak NG voice that ships in that image. Each one has sidecar
files next to the MP4:

| File | Content | Audio |
|---|---|---|
| `educational-id.mp4` | Indonesian explainer, 720×1280 | Synthetic speech, eSpeak NG (−17.3 LUFS) |
| `educational-en.mp4` | English explainer, 1920×1080 | Synthetic speech, eSpeak NG (−17.0 LUFS) |
| `faceless-short.mp4` | Faceless short-form, 720×1280 | Synthetic speech, eSpeak NG (−16.9 LUFS) |
| `product-showcase.mp4` | Product stills with lower thirds, 720×1280 | Synthetic speech, eSpeak NG (−17.2 LUFS) |
| `motion-graphics.mp4` | Data-visualisation template, 1920×1080 | Synthetic speech, eSpeak NG (−17.1 LUFS) |
| `landscape-1080p.mp4` | Cinematic letterbox, 1920×1080 | Synthetic speech, eSpeak NG (−17.6 LUFS) |

Per-sample sidecars: `.storyboard.json`, `.manifest.json`, `.qc.json`,
`.ffprobe.json`, `.srt`, `.vtt` and `.ass`, plus extracted `frames/` for visual
inspection. `examples/samples.json` indexes all six.

The visuals are **original procedural artwork**: text, shapes and gradients drawn
with Pillow by `scripts/samples.py`. The product images in `product-showcase` are
geometric stand-ins for a keyboard, not photographs of a real product, and the
data in `motion-graphics` is explicitly labelled illustrative.

No external stock images, stock video, copyrighted music or pretrained model
weights are included. The only audio is synthetic speech generated locally by
eSpeak NG, whose output carries no third-party rights.

## Upstream design references (not copied)

The architecture was informed by reading public projects, but no code from them
is included:

- MoneyPrinterTurbo
- short-video-maker
- Shortmill
- Wan
- ComfyUI
- Remotion

Pinned revisions and license notes are recorded in `docs/UPSTREAM_RESEARCH.md`.
If any of these are integrated later, pin the commit, run its tests, audit
dependencies and preserve its notices before merging code.
