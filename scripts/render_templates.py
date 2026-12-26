"""Render every content template and collect evidence.

Produces, per template:
  * the MP4
  * the QC report
  * an ffprobe summary
  * extracted frames for visual inspection

Run against a temporary data directory so it never touches real job data.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# The release image copies only ``studio/`` and ``automation/``, so when this
# script is bind-mounted from outside the image the package is found through the
# container's working directory, not through the script's own parent.
for candidate in (str(Path(__file__).resolve().parents[1]), os.getcwd()):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)


TEMPLATES = [
    # key, topic, language, scenes, aspect, resolution, voice, theme
    ("explainer", "Belajar SQL dari nol", "id", 3, "9:16", "720p", "none", ""),
    ("documentary", "The history of the printing press", "en", 3, "16:9", "1080p", "none", ""),
    ("faceless", "Three habits that save time", "en", 3, "9:16", "720p", "none", ""),
    ("technews", "Open source AI models this week", "en", 3, "9:16", "720p", "none", ""),
    ("showcase", "Introducing the Atlas keyboard", "en", 3, "9:16", "720p", "none", ""),
    ("dataviz", "Where the time goes", "en", 3, "16:9", "1080p", "none", ""),
    ("cinematic", "A quiet morning in the city", "en", 3, "16:9", "1080p", "none", ""),
]


def probe(path: Path) -> dict:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        stderr=subprocess.DEVNULL,
    )
    meta = json.loads(out)
    streams = meta.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    return {
        "width": video.get("width"),
        "height": video.get("height"),
        "video_codec": video.get("codec_name"),
        "pix_fmt": video.get("pix_fmt"),
        "fps": video.get("avg_frame_rate"),
        "audio_codec": audio.get("codec_name"),
        "duration": round(float(meta["format"]["duration"]), 3),
        "bytes": path.stat().st_size,
    }


def frames(video: Path, outdir: Path, count: int = 4) -> list[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    meta = probe(video)
    made = []
    for i in range(count):
        at = meta["duration"] * (i + 0.5) / count
        target = outdir / f"frame-{i + 1}.png"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{at:.2f}",
             "-i", str(video), "-frames:v", "1", str(target)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        made.append(target)
    return made


def main() -> int:
    from studio import config, db, worker
    from studio.api import app
    from fastapi.testclient import TestClient

    out_root = Path(os.getenv("SAMPLE_OUT", "examples/templates"))
    out_root.mkdir(parents=True, exist_ok=True)
    summary = []

    with TestClient(app) as client:
        headers = {"Authorization": "Bearer " + config.API_TOKEN}
        for key, topic, lang, scenes, aspect, resolution, voice, theme in TEMPLATES:
            body = {
                "topic": topic, "language": lang, "scenes": scenes, "aspect": aspect,
                "resolution": resolution, "voice": voice, "template": key,
                "captions": "burn",
            }
            if theme:
                body["theme"] = theme
            started = time.time()
            response = client.post(
                "/api/v1/jobs", json=body,
                headers={**headers, "Idempotency-Key": f"sample-{key}-{resolution}"},
            )
            assert response.status_code == 202, (key, response.status_code, response.text)
            job_id = response.json()["id"]
            assert worker.work_one(), "worker did not claim the job"
            job = client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()
            wall = round(time.time() - started, 2)
            print(f"{key:12s} {job['status']:10s} {wall:6.2f}s  error={job.get('error')}")
            if job["status"] != "succeeded":
                summary.append({"template": key, "status": job["status"], "error": job.get("error")})
                continue

            folder = db.job_dir(job_id, job["attempt"])
            target = out_root / f"{key}.mp4"
            shutil.copy2(folder / "video.mp4", target)
            shutil.copy2(folder / "qc.json", out_root / f"{key}.qc.json")
            shutil.copy2(folder / "plan.json", out_root / f"{key}.storyboard.json")
            shutil.copy2(folder / "manifest.json", out_root / f"{key}.manifest.json")
            for name in ("captions.srt", "captions.vtt", "captions.ass"):
                src = folder / name
                if src.is_file():
                    shutil.copy2(src, out_root / f"{key}.{name.split('.')[1]}")

            qc = json.loads((folder / "qc.json").read_text())
            meta = probe(target)
            shots = frames(target, out_root / "frames" / key)
            summary.append({
                "template": key,
                "status": job["status"],
                "wall_seconds": wall,
                "video": meta,
                "qc_passed": qc["passed"],
                "qc_checks": len(qc["checks"]),
                "qc_all_true": all(qc["checks"].values()),
                "loudness": qc.get("loudness_lufs"),
                "subtitle_cues": qc.get("subtitle_cues"),
                "template_report": qc.get("template"),
                "letterbox": qc.get("letterbox"),
                "intro_card": qc.get("intro_card"),
                "outro_card": qc.get("outro_card"),
                "frames": [p.relative_to(out_root).as_posix() for p in shots],
                "mp4": target.relative_to(out_root).as_posix(),
            })

    report = out_root / "summary.json"
    # Paths are relative to this directory so the evidence survives being moved,
    # unzipped on another machine, or rendered inside a container.
    payload = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "image": os.getenv("SAMPLE_IMAGE", "hau-video-studio (production image)"),
        "ffmpeg": subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0],
        "provenance": (
            "Original procedural artwork drawn with Pillow by scripts/render_templates.py. "
            "No stock media, copyrighted music or pretrained weights are used. "
            "Narration is synthetic speech from the local engine."
        ),
        "templates": summary,
    }
    report.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    ok = [s for s in summary if s.get("status") == "succeeded"]
    print(f"\n{len(ok)}/{len(TEMPLATES)} templates rendered")
    for entry in summary:
        if entry.get("status") != "succeeded":
            print("  FAILED", entry)
    return 0 if len(ok) == len(TEMPLATES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
