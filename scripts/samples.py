"""Generate the six release sample videos inside the production image.

Why this runs in the container
------------------------------
The samples must demonstrate what the *shipped* image does. That image carries
espeak-ng (including the Indonesian voice) and Debian's FFmpeg 5.1. Rendering on
the Windows dev host would use SAPI and a different FFmpeg build, so the evidence
would not describe the product.

Every sample is a real render through the public API and the normal worker:
storyboard, assets, TTS, subtitles, FFmpeg, QC. Nothing is a mock. Each sample
writes the MP4 plus its storyboard, QC report, manifest, ffprobe metadata and
extracted frames so a reviewer can check the claims without trusting this script.

Usage (from the repo root, inside the container):
    python scripts/samples.py --out /samples
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# The production image mounts this script from outside /app, so the working
# directory is the reliable import root there.
if os.getcwd() not in sys.path:
    sys.path.insert(0, os.getcwd())

# --------------------------------------------------------------------------
# The six required samples
# --------------------------------------------------------------------------
# ``assets`` are staged from repo files (original procedural artwork). The
# ``landscape-1080p`` and ``product-showcase`` samples use uploaded stills so the
# asset pipeline is exercised, not just procedural cards.
SAMPLES = [
    {
        "name": "educational-id",
        "topic": "Cara kerja mesin pencari dalam satu menit",
        "language": "id",
        "scenes": 3,
        "aspect": "9:16",
        "resolution": "720p",
        "voice": "auto",
        "template": "explainer",
        "captions": "burn",
        "note": "Indonesian narration with burned subtitles, educational explainer.",
    },
    {
        "name": "educational-en",
        "topic": "How a search engine decides what you see",
        "language": "en",
        "scenes": 3,
        "aspect": "16:9",
        "resolution": "1080p",
        "voice": "auto",
        "template": "explainer",
        "captions": "both",
        "note": "English narration, subtitle sidecars plus burned captions.",
    },
    {
        "name": "faceless-short",
        "topic": "Three habits that quietly save an hour a day",
        "language": "en",
        "scenes": 3,
        "aspect": "9:16",
        "resolution": "720p",
        "voice": "auto",
        "template": "faceless",
        "captions": "burn",
        "note": "Vertical short-form pacing, hard cuts, bold type.",
    },
    {
        "name": "product-showcase",
        "topic": "The Atlas mechanical keyboard",
        "language": "en",
        "scenes": 3,
        "aspect": "9:16",
        "resolution": "720p",
        "voice": "auto",
        "template": "showcase",
        "captions": "burn",
        "assets": ["product-still.png", "product-detail.png", "product-wide.png"],
        "note": "Uploaded stills composed with lower thirds and Ken Burns motion.",
    },
    {
        "name": "motion-graphics",
        "topic": "Where a working week actually goes",
        "language": "en",
        "scenes": 3,
        "aspect": "16:9",
        "resolution": "1080p",
        "voice": "auto",
        "template": "dataviz",
        "captions": "both",
        "note": "Animated bar charts drawn from storyboard data points.",
    },
    {
        "name": "landscape-1080p",
        "topic": "A quiet morning in the city",
        "language": "en",
        "scenes": 3,
        "aspect": "16:9",
        "resolution": "1080p",
        "voice": "auto",
        "template": "cinematic",
        "captions": "both",
        "assets": ["city-dawn.png", "city-street.png", "city-window.png"],
        "note": "2.39:1 letterbox, film grain, intro and outro title cards.",
    },
]


# --------------------------------------------------------------------------
# Original procedural artwork (no downloads, no third-party media)
# --------------------------------------------------------------------------
def _art(root: Path) -> dict[str, Path]:
    """Draw the still images the showcase samples need.

    These are generated locally with Pillow, so provenance is "original" and the
    repository ships no copyrighted media.
    """
    from PIL import Image, ImageDraw, ImageFilter

    root.mkdir(parents=True, exist_ok=True)
    made: dict[str, Path] = {}

    def save(name: str, image) -> None:
        target = root / name
        image.convert("RGB").save(target, "PNG")
        made[name] = target

    # Product still: a keyboard rendered as geometry, not a stock photo. The
    # frame is 9:16 so the hero crop fills a vertical video without dead space.
    key_w, key_h = 1440, 2560
    board = Image.new("RGB", (key_w, key_h), (20, 22, 28))
    draw = ImageDraw.Draw(board)
    # Soft vignette backdrop behind the product.
    draw.ellipse((-700, 500, 2100, 3300), fill=(32, 36, 46))
    draw.ellipse((200, 1400, 1240, 2400), fill=(44, 48, 60))
    base_x, base_w, base_h = 170, 1100, 400
    base_y = 1080
    draw.rounded_rectangle(
        (base_x, base_y, base_x + base_w, base_y + base_h), radius=34, fill=(62, 66, 78)
    )
    # Key grid: 5 rows of 11, filling the plate.
    for row in range(5):
        for col in range(11):
            kx = base_x + 34 + col * 94
            ky = base_y + 30 + row * 68
            shade = 214 if row < 4 else 168
            draw.rounded_rectangle(
                (kx, ky, kx + 80, ky + 54), radius=11,
                fill=(shade, shade + 5, shade + 12),
            )
    draw.rounded_rectangle(
        (base_x, base_y + base_h - 74, base_x + base_w, base_y + base_h - 26),
        radius=18, fill=(94, 100, 116),
    )
    # Warm rim light from the lower right.
    rim = Image.new("RGB", (key_w, key_h), (0, 0, 0))
    ImageDraw.Draw(rim).ellipse((700, 1500, 2000, 3000), fill=(64, 44, 22))
    board = Image.blend(board, rim, 0.16)
    save("product-still.png", board.filter(ImageFilter.SMOOTH))

    # Product detail: a close crop of the key plate with a warm rim light.
    detail = board.crop((260, 1040, 1300, 1500)).resize((1440, 638), Image.LANCZOS)
    glow = Image.new("RGB", detail.size, (0, 0, 0))
    ImageDraw.Draw(glow).ellipse((-300, -420, 1100, 1200), fill=(78, 50, 22))
    save("product-detail.png", Image.blend(detail, glow, 0.2).filter(ImageFilter.GaussianBlur(0.6)))

    # Third view: the board seen from further back on a desk surface.
    wide = Image.new("RGB", (1440, 2560), (26, 28, 34))
    wdraw = ImageDraw.Draw(wide)
    wdraw.ellipse((-400, 900, 1840, 3140), fill=(38, 40, 50))
    wdraw.rectangle((0, 1560, 1440, 2560), fill=(46, 40, 36))  # desk
    wdraw.rounded_rectangle((210, 1240, 1230, 1580), radius=30, fill=(60, 64, 76))
    for row in range(4):
        for col in range(10):
            kx = 250 + col * 96
            ky = 1272 + row * 72
            wdraw.rounded_rectangle((kx, ky, kx + 82, ky + 56), radius=10,
                                    fill=(206 - row * 12,) * 3)
    save("product-wide.png", wide.filter(ImageFilter.GaussianBlur(1.2)))

    # City scenes: gradient skies with simple architecture silhouettes.
    def city(name: str, sky, haze, buildings) -> None:
        width, height = 1920, 1080
        canvas = Image.new("RGB", (width, height), sky[0])
        draw = ImageDraw.Draw(canvas)
        for y in range(height):
            t = y / height
            draw.line(
                (0, y, width, y),
                fill=tuple(int(sky[0][i] + (sky[1][i] - sky[0][i]) * t) for i in range(3)),
            )
        # Sun / haze glow
        draw.ellipse((1250, 180, 1650, 580), fill=haze)
        canvas = canvas.filter(ImageFilter.GaussianBlur(18))
        draw = ImageDraw.Draw(canvas)
        for x, w, h, shade in buildings:
            draw.rectangle((x, height - h, x + w, height), fill=shade)
            # Lit windows
            for wy in range(height - h + 40, height - 60, 70):
                for wx in range(x + 24, x + w - 24, 54):
                    if (wx * 7 + wy * 3) % 11 < 5:
                        draw.rectangle((wx, wy, wx + 22, wy + 30), fill=(232, 196, 132))
        save(name, canvas.filter(ImageFilter.GaussianBlur(0.8)))

    city(
        "city-dawn.png",
        ((24, 30, 54), (222, 132, 96)),
        (250, 160, 120),
        [(60, 210, 520, (26, 28, 40)), (300, 160, 700, (32, 34, 48)),
         (480, 260, 430, (22, 24, 36)), (760, 190, 610, (30, 32, 46)),
         (980, 300, 500, (24, 26, 38)), (1300, 220, 660, (34, 36, 50)),
         (1540, 260, 470, (26, 28, 40))],
    )
    city(
        "city-street.png",
        ((30, 38, 58), (140, 148, 166)),
        (196, 190, 176),
        [(0, 240, 380, (38, 40, 54)), (260, 180, 520, (44, 46, 60)),
         (460, 300, 340, (34, 36, 50)), (790, 210, 470, (42, 44, 58)),
         (1020, 280, 620, (36, 38, 52)), (1320, 240, 400, (46, 48, 62)),
         (1580, 340, 560, (38, 40, 54))],
    )
    city(
        "city-window.png",
        ((20, 24, 38), (72, 82, 106)),
        (128, 120, 130),
        [(0, 300, 700, (28, 30, 44)), (320, 220, 480, (36, 38, 52)),
         (560, 340, 760, (26, 28, 42)), (920, 260, 520, (34, 36, 50)),
         (1200, 320, 640, (28, 30, 44)), (1540, 380, 420, (32, 34, 48))],
    )
    return made


# --------------------------------------------------------------------------
# ffprobe
# --------------------------------------------------------------------------
def probe(path: Path) -> dict:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        stderr=subprocess.DEVNULL,
    )
    meta = json.loads(out)
    streams = meta.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    fmt = meta.get("format", {})
    return {
        "path": path.name,
        "width": video.get("width"),
        "height": video.get("height"),
        "video_codec": video.get("codec_name"),
        "pix_fmt": video.get("pix_fmt"),
        "profile": video.get("profile"),
        "avg_frame_rate": video.get("avg_frame_rate"),
        "audio_codec": audio.get("codec_name"),
        "audio_sample_rate": audio.get("sample_rate"),
        "audio_channels": audio.get("channels"),
        "duration_seconds": round(float(fmt.get("duration", 0)), 3),
        "size_bytes": int(fmt.get("size", 0)),
        "bitrate": int(fmt.get("bit_rate", 0)),
        "format_name": fmt.get("format_name"),
    }


def frames(video: Path, outdir: Path, count: int = 5) -> list[str]:
    outdir.mkdir(parents=True, exist_ok=True)
    duration = probe(video)["duration_seconds"]
    made = []
    for index in range(count):
        at = duration * (index + 0.5) / count
        target = outdir / f"frame-{index + 1:02d}.png"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{at:.2f}",
             "-i", str(video), "-frames:v", "1", str(target)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        made.append(str(target.relative_to(outdir.parent.parent)))
    return made


def audio_stats(path: Path) -> dict:
    """Measure the real audio: peak, RMS and silence, so 'has audio' is provable."""
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", str(path), "-af",
             "volumedetect,astats=metadata=1", "-f", "null", "-"],
            capture_output=True, text=True, timeout=180,
        ).stderr
    except (subprocess.SubprocessError, OSError):
        return {}
    stats: dict = {}
    for line in out.splitlines():
        # FFmpeg prefixes filter output with "[Parsed_volumedetect_0 @ 0x...]".
        if "mean_volume:" in line:
            stats["mean_volume_db"] = float(line.split("mean_volume:")[1].split("dB")[0].strip())
        elif "max_volume:" in line:
            stats["max_volume_db"] = float(line.split("max_volume:")[1].split("dB")[0].strip())
    silent = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-af",
         "silencedetect=n=-45dB:d=0.4", "-f", "null", "-"],
        capture_output=True, text=True, timeout=180,
    ).stderr
    stats["silence_events"] = silent.count("silence_start")
    return stats


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="/samples")
    parser.add_argument("--only", default="", help="comma-separated sample names")
    parser.add_argument("--frames", type=int, default=5)
    args = parser.parse_args()

    from fastapi.testclient import TestClient

    from studio import config, db, templates
    from studio.api import app
    from studio.worker import work_one

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    art_root = Path(os.getenv("SAMPLE_ASSET_DIR", str(out_root / "_artwork")))
    artwork = _art(art_root)

    wanted = {n.strip() for n in args.only.split(",") if n.strip()}
    summary = []
    started_all = time.time()

    with TestClient(app) as client:
        headers = {"Authorization": "Bearer " + config.API_TOKEN}

        # Upload the procedural stills once and remember their asset ids.
        asset_ids: dict[str, str] = {}
        for name, path in artwork.items():
            response = client.post(
                "/api/v1/assets",
                content=path.read_bytes(),
                headers={
                    **headers,
                    "Content-Type": "image/png",
                    "X-Filename": name,
                    "X-License": "original:procedural artwork by this project",
                    "X-Attribution": "Hau AI Video Studio (generated)",
                },
            )
            assert response.status_code in (200, 201), (name, response.status_code, response.text)
            asset_ids[name] = response.json()["id"]

        for spec in SAMPLES:
            if wanted and spec["name"] not in wanted:
                continue
            body = {
                "topic": spec["topic"],
                "language": spec["language"],
                "scenes": spec["scenes"],
                "aspect": spec["aspect"],
                "resolution": spec["resolution"],
                "voice": spec["voice"],
                "template": spec["template"],
                "captions": spec["captions"],
                "asset_ids": [asset_ids[a] for a in spec.get("assets", [])],
            }
            started = time.time()
            response = client.post(
                "/api/v1/jobs", json=body,
                headers={**headers, "Idempotency-Key": f"sample-{spec['name']}-v1"},
            )
            if response.status_code != 202:
                print(f"  QUEUE FAILED {spec['name']}: {response.status_code} {response.text[:200]}")
                summary.append({"name": spec["name"], "status": "queue_failed",
                                "detail": response.text[:400]})
                continue
            job_id = response.json()["id"]
            if not work_one():
                print(f"  worker could not claim {spec['name']}")
            job = client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()
            wall = round(time.time() - started, 2)
            print(f"{spec['name']:20s} {job['status']:10s} {wall:7.2f}s  {job.get('error') or ''}")

            entry = {
                "name": spec["name"],
                "status": job["status"],
                "error": job.get("error"),
                "wall_seconds": wall,
                "request": body,
                "note": spec["note"],
                "template_label": templates.get(spec["template"]).label,
            }
            if job["status"] != "succeeded":
                summary.append(entry)
                continue

            folder = db.job_dir(job_id, job["attempt"])
            target = out_root / f"{spec['name']}.mp4"
            shutil.copy2(folder / "video.mp4", target)
            for src, dest in (
                ("plan.json", f"{spec['name']}.storyboard.json"),
                ("storyboard.json", f"{spec['name']}.storyboard-record.json"),
                ("qc.json", f"{spec['name']}.qc.json"),
                ("manifest.json", f"{spec['name']}.manifest.json"),
                ("captions.srt", f"{spec['name']}.srt"),
                ("captions.vtt", f"{spec['name']}.vtt"),
                ("captions.ass", f"{spec['name']}.ass"),
            ):
                if (folder / src).is_file():
                    shutil.copy2(folder / src, out_root / dest)

            meta = probe(target)
            (out_root / f"{spec['name']}.ffprobe.json").write_text(
                json.dumps(meta, indent=2), encoding="utf-8"
            )
            shots = frames(target, out_root / "frames" / spec["name"], count=args.frames)
            qc = json.loads((folder / "qc.json").read_text())
            manifest = json.loads((folder / "manifest.json").read_text())

            entry.update(
                video=meta,
                qc_passed=qc["passed"],
                qc_checks=qc["checks"],
                qc_checks_total=len(qc["checks"]),
                qc_checks_failed=[k for k, v in qc["checks"].items() if not v],
                loudness_lufs=qc.get("loudness_lufs"),
                voice_engine=qc.get("voice_engine"),
                subtitle_cues=qc.get("subtitle_cues"),
                subtitle_report=qc.get("subtitles"),
                audio=audio_stats(target),
                assets=manifest.get("assets", []),
                frames=shots,
            )
            summary.append(entry)

    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "image": os.getenv("SAMPLE_IMAGE", "hau-video-studio (production image)"),
        "total_wall_seconds": round(time.time() - started_all, 2),
        "ffmpeg": subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0],
        "samples": summary,
    }
    (out_root / "samples.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    ok = [s for s in summary if s.get("status") == "succeeded"]
    print(f"\n{len(ok)}/{len(summary)} samples rendered in {report['total_wall_seconds']}s")
    for entry in summary:
        if entry.get("status") != "succeeded":
            print("  FAILED", entry["name"], entry.get("error") or entry.get("detail"))
    return 0 if len(ok) == len(summary) and summary else 1


if __name__ == "__main__":
    raise SystemExit(main())
