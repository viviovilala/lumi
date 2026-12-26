"""Job execution: the 15-step pipeline as one traced, cancellable function.

Ordering follows the platform spec:
validate -> storyboard -> (approval) -> scene planning -> assets -> voice ->
subtitles -> timeline composition -> render -> QC -> finalise.

Every stage is bounded by its own timeout, records a job event, checks for
cancellation, and renews the worker lease. Nothing model-generated is executed.
"""
from __future__ import annotations

import json
import math
import shutil
import time
from pathlib import Path

from .. import config, db, planner, templates
from ..errors import (
    CancelledError,
    CapabilityError,
    LeaseLostError,
    MediaError,
    RenderError,
    StudioError,
    TimeoutError_,
    classify,
)
from ..media import assets as asset_store
from ..media import subtitles, tts
from ..render import (
    SceneRender,
    build_segment,
    burn_subtitles,
    compose_overlay,
    concat_segments,
    cover_image,
    dimensions,
    probe,
    quality_check,
    render_card,
    render_overlay,
    theme,
    THEMES,
)
from ..schema import JobRequest, Storyboard
from .stages import progress_between, stage as get_stage


class Progress:
    """Progress reporter that also enforces cancellation and lease renewal."""

    def __init__(self, job_id: str, attempt: int):
        self.job_id = job_id
        self.attempt = attempt
        self.current = "validate"
        self._last = 0

    def __call__(self, percent: int, label: str | None = None) -> None:
        self.current = label or self.current
        if not db.heartbeat(self.job_id, self.attempt):
            raise LeaseLostError("Job lease was lost; another worker owns this job")
        if db.cancel_requested(self.job_id, self.attempt):
            raise CancelledError("Job cancelled by operator")
        percent = max(self._last, min(99, int(percent)))
        self._last = percent
        stage_key = self.current if self.current in {
            "validate", "storyboard", "assets", "voice", "subtitles",
            "compose", "render", "qc", "finalize",
        } else "render"
        db.update(self.job_id, self.attempt, "running", percent, stage_key)

    def within(self, key: str, fraction: float, label: str | None = None) -> None:
        self.current = key
        self(progress_between(key, fraction), label or key)

    def check(self) -> None:
        if not db.heartbeat(self.job_id, self.attempt):
            raise LeaseLostError("Job lease was lost")
        if db.cancel_requested(self.job_id, self.attempt):
            raise CancelledError("Job cancelled by operator")


def _scene_visuals(req: JobRequest, board: Storyboard, workdir: Path, width: int, height: int):
    """Map scene asset requirements onto real, validated assets.

    Explicit ``image``/``video`` requirements consume matching assets in order.
    A ``card`` scene also picks up a supplied still image when one is available,
    because an operator who uploaded assets expects to see them on screen.
    """
    available = asset_store.resolve_for_render(req.asset_ids) if req.asset_ids else []
    images = [a for a in available if a["kind"] == "image"]
    videos = [a for a in available if a["kind"] == "video"]
    visuals: list[dict] = []
    image_cursor = 0
    video_cursor = 0
    for index, scene in enumerate(board.scenes):
        wanted = (scene.asset.kind if scene.asset else "card")
        chosen = None
        if wanted in {"image", "stock_image"}:
            if images:
                chosen = images[image_cursor % len(images)]
                image_cursor += 1
        elif wanted in {"video", "stock_video"}:
            if videos:
                chosen = videos[video_cursor % len(videos)]
                video_cursor += 1
        elif images and image_cursor < len(images):
            # Demo/card scene with operator-supplied stills: use them in order.
            chosen = images[image_cursor]
            image_cursor += 1
        visuals.append(
            {"scene": scene, "asset": chosen, "kind": "card" if chosen is None else chosen["kind"]}
        )
    return visuals


def _lower_third_subtitle(node, *, captions_burned: bool) -> str:
    """Viewer-facing copy for a lower third.

    ``Scene.body`` is a script direction written for the producer, so it must
    never be printed on screen. When burned subtitles already carry the
    narration, repeating it in the lower third is visual noise, so the panel
    only prints its heading (plus an explicit on-screen text if it differs).
    """
    if captions_burned:
        text = " ".join((node.on_screen_text or "").split())
        return text[:120] if text and text != node.heading else ""
    for candidate in (node.on_screen_text, node.narration):
        text = " ".join((candidate or "").split())
        if text and text != node.heading:
            return text[:120]
    return ""


def _prepare_visual(
    item: dict,
    *,
    workdir: Path,
    index: int,
    total: int,
    title: str,
    width: int,
    height: int,
    aspect: str,
    palette: dict,
    seed: int,
    show_caption: bool = True,
    template=None,
    captions_burned: bool = False,
    reserve_bottom: int = 0,
) -> SceneRender:
    from .. import cinema, templates

    tpl = template or templates.get(None)
    scene = item["scene"]
    asset = item["asset"]
    node = SceneRender(
        index=index,
        kind=item["kind"],
        seconds=float(scene.seconds),
        narration=scene.narration,
        heading=scene.heading,
        body=scene.body,
        on_screen_text=scene.on_screen_text or "",
        asset_id=asset["id"] if asset else None,
        asset_license=(asset["license"] if asset else "original:procedural-card"),
    )
    # With burned captions the narration is already on screen at the bottom of
    # the frame. Drawing the card body as well printed the same sentence twice,
    # so the body is suppressed and the caption carries the spoken line.
    node.extra["suppress_body"] = bool(captions_burned)
    stem = workdir / f"scene-{index}"

    # Data-visualisation template: bars are drawn from the scene's data points.
    if tpl.requires_data and getattr(scene, "data", None):
        node.kind = "data"
        points = [{"label": p.label, "value": p.value} for p in scene.data]
        node.image = cinema.draw_bars(
            Path(f"{stem}-bars.png"),
            points=points,
            width=width,
            height=height,
            palette=palette,
            title=scene.heading,
            reveal=1.0,
        )
        node.extra["data"] = points
        if tpl.vignette or tpl.grain:
            from PIL import Image

            with Image.open(node.image) as canvas:
                graded = cinema.grade(
                    canvas, vignette_strength=tpl.vignette,
                    grain_amount=tpl.grain, seed=seed + index,
                )
            graded.save(node.image, "PNG")
        return node

    if asset is None:
        node.image = render_card(
            Path(f"{stem}-card.png"),
            title=title,
            scene=node,
            index=index,
            total=total,
            width=width,
            height=height,
            aspect=aspect,
            palette=palette,
            seed=seed + index,
            show_caption=show_caption,
            template=tpl,
            reserve_bottom=reserve_bottom,
        )
        return node

    source = Path(asset["path"])
    # The lower third prints the heading and body itself, so the scrim overlay
    # must not repeat them.
    node.extra["suppress_copy"] = bool(tpl.lower_third)
    overlay = render_overlay(
        Path(f"{stem}-overlay.png"),
        scene=node,
        title=title,
        index=index,
        total=total,
        width=width,
        height=height,
        palette=palette,
        show_caption=show_caption,
    )
    if asset["kind"] == "image":
        base = cover_image(source, Path(f"{stem}-base.png"), width, height, zoom=1.04)
        node.image = compose_overlay(base, overlay, Path(f"{stem}-image.png"))
        # Cinematic templates grade the composited frame, not the raw asset.
        if tpl.vignette or tpl.grain or tpl.letterbox:
            from PIL import Image

            with Image.open(node.image) as canvas:
                graded = cinema.grade(
                    canvas, vignette_strength=tpl.vignette,
                    grain_amount=tpl.grain, seed=seed + index,
                )
                if tpl.letterbox:
                    graded = cinema.letterbox(graded)
            graded.save(node.image, "PNG")
        if tpl.lower_third:
            # ``body`` is a script direction, not on-screen copy. Printing it
            # under a lower third exposed authoring notes to the viewer, so the
            # subtitle uses the spoken line instead.
            third = cinema.lower_third(
                Path(f"{stem}-third.png"),
                title=node.heading,
                subtitle=_lower_third_subtitle(node, captions_burned=captions_burned),
                width=width,
                height=height,
                palette=palette,
            )
            node.image = compose_overlay(node.image, third, Path(f"{stem}-image.png"))
        # Bars are drawn last so they sit over the graded image and any overlay,
        # exactly as they do on procedural cards.
        if tpl.letterbox:
            from PIL import Image

            with Image.open(node.image) as canvas:
                bars = cinema.letterbox(canvas)
            bars.save(node.image, "PNG")
    else:
        node.video = source
        node.image = overlay
        if tpl.lower_third:
            third = cinema.lower_third(
                Path(f"{stem}-third.png"),
                title=node.heading,
                subtitle=_lower_third_subtitle(node, captions_burned=captions_burned),
                width=width,
                height=height,
                palette=palette,
            )
            node.image = compose_overlay(node.image, third, Path(f"{stem}-third-full.png"))
    return node


def _card_segment(
    workdir: Path,
    *,
    path: Path,
    seconds: float,
    width: int,
    height: int,
    fps: int,
    template=None,
) -> Path:
    """Render a still title card to a silent clip at the template's pace."""
    from .. import templates

    tpl = template or templates.get(None)
    out = path.with_suffix(".mp4")
    vf = f"format=yuv420p,setsar=1"
    reveal = {"fade": "fade=t=in:st=0:d=0.9", "rise": "fade=t=in:st=0:d=0.7"}.get(
        tpl.reveal, "fade=t=in:st=0:d=0.7"
    )
    from ..render import run

    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-loop", "1", "-framerate", str(fps), "-i", str(path),
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
        "-t", f"{seconds:.3f}",
        "-vf", f"{vf},{reveal}",
        "-c:v", "libx264", "-preset", config.FFMPEG_PRESET, "-crf", str(config.FFMPEG_CRF),
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-threads", str(config.FFMPEG_THREADS), "-filter_threads", "1",
        "-c:a", "aac", "-ar", "48000", "-ac", "1", "-b:a", "96k",
        str(out),
    ])
    return out


def _render_scene(
    node: SceneRender,
    workdir: Path,
    *,
    width,
    height,
    fps,
    audio: Path | None,
    audio_seconds: float,
    template=None,
):
    from .. import templates

    tpl = template or templates.get(None)
    if node.video is not None and node.image is not None:
        # Clip + overlay: burn the text PNG onto the trimmed clip.
        base = workdir / f"scene-{node.index}-clip.mp4"
        build_segment(
            SceneRender(index=node.index, kind="video", seconds=node.seconds,
                        video=node.video, image=None),
            base,
            width=width, height=height, fps=fps,
            audio_source=audio, audio_seconds=audio_seconds,
            template=tpl,
        )
        out = workdir / f"segment-{node.index}.mp4"
        from ..render import run

        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(base), "-i", str(node.image),
            "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto,format=yuv420p[v]",
            "-map", "[v]", "-map", "0:a?",
            "-c:v", "libx264", "-preset", config.FFMPEG_PRESET, "-crf", str(config.FFMPEG_CRF),
            "-pix_fmt", "yuv420p", "-r", str(fps),
            "-threads", str(config.FFMPEG_THREADS), "-filter_threads", "1",
            "-c:a", "aac", "-ar", "48000", "-ac", "1",
            "-t", f"{node.seconds:.3f}", str(out),
        ])
        base.unlink(missing_ok=True)
        return out
    out = workdir / f"segment-{node.index}.mp4"
    return build_segment(node, out, width=width, height=height, fps=fps,
                         audio_source=audio, audio_seconds=audio_seconds,
                         template=tpl)


def execute(job: dict, progress: Progress) -> dict:
    """Run the full pipeline for a claimed job. Returns the final manifest."""
    req = JobRequest.model_validate(job["request"])
    job_id = job["id"]
    attempt = job["attempt"]
    workdir = db.job_dir(job_id, attempt)
    workdir.mkdir(parents=True, exist_ok=True)
    started = time.time()

    # ---------------------------------------------------------------- 1. validate
    progress.within("validate", 0.3)
    if req.mode == "harouter" and not config.HAROUTER_KEY:
        raise CapabilityError("Live generation requested but HAROUTER_API_KEY is not set")
    if req.mode == "harouter" and req.model not in config.MODEL_ALLOWLIST:
        raise CapabilityError("Requested model is not in the configured allowlist")
    width, height = dimensions(req.aspect, req.resolution)
    # A template supplies its own default theme and transition when the request
    # did not override them, so choosing "cinematic" does not stay "ink/crossfade".
    tpl = templates.get(req.template)
    theme_name = req.theme if req.theme != "ink" or tpl.default_theme == "ink" else tpl.default_theme
    palette = theme(theme_name)
    transition_mode = req.transition or tpl.default_transition
    seed = req.seed if req.seed is not None else abs(hash(job_id)) % 10000
    progress.within("validate", 1.0)

    # -------------------------------------------------------------- 2. storyboard
    storyboard_source = "generated"
    if req.storyboard_id:
        stored = (
            db.get_storyboard(req.storyboard_id, req.storyboard_version)
            if req.storyboard_version
            else db.approved_storyboard(req.storyboard_id)
        )
        if not stored:
            raise MediaError("Referenced storyboard version does not exist")
        if stored["status"] != "approved" and not req.storyboard_version:
            raise MediaError("Storyboard has not been approved")
        board = Storyboard.model_validate(stored["storyboard"])
        storyboard_source = f"stored:v{stored['version']}"
        storyboard_id, storyboard_version = stored["id"], stored["version"]
        progress.within("storyboard", 1.0, "storyboard")
    else:
        progress.within("storyboard", 0.1)
        board = planner.generate_storyboard(req)
        progress.within("storyboard", 0.8)
        storyboard_id = job_id
        storyboard_version = db.save_storyboard(
            storyboard_id,
            json.loads(board.model_dump_json()),
            status="approved" if req.mode == "demo" else "draft",
            job_id=job_id,
        )
        progress.within("storyboard", 1.0)

    if len(board.scenes) != req.scenes:
        raise MediaError("Storyboard scene count does not match the request")

    plan_path = workdir / "plan.json"
    plan_path.write_text(board.model_dump_json(indent=2), encoding="utf-8")
    storyboard_path = workdir / "storyboard.json"
    storyboard_path.write_text(
        json.dumps(
            {"id": storyboard_id, "version": storyboard_version, "source": storyboard_source},
            indent=2,
        ),
        encoding="utf-8",
    )
    with db.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET storyboard_id=?, storyboard_version=? WHERE id=?",
            (storyboard_id, storyboard_version, job_id),
        )

    # ------------------------------------------------------------------ 3. assets
    progress.within("assets", 0.2)
    visuals = _scene_visuals(req, board, workdir, width, height)
    progress.within("assets", 0.6)

    # ------------------------------------------------------------------- 4. voice
    voice_engine = None
    audio_by_scene: list[Path | None] = []
    durations: list[float] = []
    if req.voice != "none":
        progress.within("voice", 0.05)
        engine_name = None if req.voice == "auto" else req.voice
        for index, item in enumerate(visuals):
            progress.check()
            scene = item["scene"]
            result = tts.synthesize_scene(
                scene.narration,
                language=req.language,
                workdir=workdir / f"voice-{index}",
                voice_id=req.voice_id,
                engine=engine_name,
            )
            voice_engine = result["engine"]
            audio_by_scene_path = result["path"]
            audio_by_scene.append(audio_by_scene_path)
            measured = result["duration"]
            # Extend the scene so the narration always fits.
            needed = math.ceil((measured + 0.45) * 10) / 10
            if needed > config.MAX_SCENE_SECONDS:
                raise MediaError(
                    f"Scene {index + 1} narration is {measured:.1f}s, above the "
                    f"{config.MAX_SCENE_SECONDS}s per-scene limit"
                )
            durations.append(max(float(scene.seconds), needed))
            progress.within("voice", (index + 1) / len(visuals))
    else:
        durations = [float(item["scene"].seconds) for item in visuals]
        audio_by_scene = [None] * len(visuals)
        progress.within("voice", 1.0, "voice")

    total_seconds = round(sum(durations), 3)

    # --------------------------------------------------------------- 5. subtitles
    progress.within("subtitles", 0.3)
    # Subtitles start after the intro card, so the cursor begins there. Without
    # this every cue would be early by the intro length on cinematic templates.
    cursor = 2.6 if tpl.intro_card else 0.0
    cue_input = []
    for index, item in enumerate(visuals):
        cue_input.append(
            {
                "narration": item["scene"].narration,
                "on_screen_text": item["scene"].on_screen_text,
                "seconds": durations[index],
                "start": cursor,
                "duration": durations[index],
            }
        )
        cursor += durations[index]
    cues = subtitles.build_cues(cue_input)
    srt_path = workdir / "captions.srt"
    vtt_path = workdir / "captions.vtt"
    ass_path = workdir / "captions.ass"
    srt_path.write_text(subtitles.to_srt(cues), encoding="utf-8")
    vtt_path.write_text(subtitles.to_vtt(cues), encoding="utf-8")
    ass_path.write_text(
        subtitles.to_ass(
            cues, width=width, height=height, theme=palette,
            # A lower third occupies the bottom of the frame, so burned
            # subtitles are lifted clear of it.
            bottom_ratio=0.30 if tpl.lower_third else 0.14,
        ),
        encoding="utf-8",
    )
    readability = subtitles.readability_report(cues)
    progress.within("subtitles", 1.0)

    # ----------------------------------------------------------------- 6. compose
    # Resolved here (not at the end) because the card renderer must know
    # whether burned subtitles will supply the caption text.
    caption_mode = req.captions or config.CAPTION_MODE
    show_caption = caption_mode in {"card", "both"}
    captions_burned = caption_mode in {"burn", "both"}
    # Burned subtitles occupy the bottom of the frame. In ``both`` mode the card
    # caption panel must stay above that band, so the reserve is the ASS bottom
    # margin plus the height of two caption lines.
    bottom_ratio = 0.30 if tpl.lower_third else 0.14
    reserve_bottom = (
        int(height * bottom_ratio) + int(min(width, height) * 0.13)
        if captions_burned
        else 0
    )
    progress.within("compose", 0.1)
    nodes: list[SceneRender] = []
    for index, item in enumerate(visuals):
        progress.check()
        node = _prepare_visual(
            item,
            workdir=workdir,
            index=index,
            total=len(visuals),
            title=board.meta.title,
            width=width,
            height=height,
            aspect=req.aspect,
            palette=palette,
            seed=seed,
            show_caption=show_caption,
            template=tpl,
            captions_burned=captions_burned,
            reserve_bottom=reserve_bottom,
        )
        node.seconds = durations[index]
        node.audio = audio_by_scene[index]
        nodes.append(node)
        progress.within("compose", (index + 1) / len(visuals))

    # ------------------------------------------------------------------ 7. render
    segments: list[Path] = []
    # Branded intro card: a generated title card, not stock footage.
    if tpl.intro_card:
        from .. import cinema

        intro_png = cinema.title_card(
            workdir / "intro.png",
            title=board.meta.title,
            subtitle=board.meta.hook or "",
            width=width,
            height=height,
            palette=palette,
        )
        segments.append(
            _card_segment(
                workdir, path=intro_png, seconds=2.6,
                width=width, height=height, fps=config.RENDER_FPS, template=tpl,
            )
        )
        progress.within("render", 0.05)

    for index, node in enumerate(nodes):
        progress.check()
        segments.append(
            _render_scene(
                node,
                workdir,
                width=width,
                height=height,
                fps=config.RENDER_FPS,
                audio=node.audio,
                audio_seconds=durations[index],
                template=tpl,
            )
        )
        progress.within("render", (index + 1) / len(nodes) * 0.8)

    # Branded outro card.
    if tpl.outro_card:
        from .. import cinema

        outro_png = cinema.title_card(
            workdir / "outro.png",
            title=board.meta.title,
            subtitle="",
            width=width,
            height=height,
            palette=palette,
        )
        segments.append(
            _card_segment(
                workdir, path=outro_png, seconds=2.2,
                width=width, height=height, fps=config.RENDER_FPS, template=tpl,
            )
        )

    composed = workdir / "composed.mp4"
    concat_segments(segments, composed, fps=config.RENDER_FPS, mode=transition_mode)
    progress.within("render", 0.88)

    final = workdir / "video.mp4"
    if caption_mode in {"burn", "both"}:
        burned = workdir / "video.burned.mp4"
        burn_subtitles(composed, ass_path, burned)
        burned.replace(final)
        composed.unlink(missing_ok=True)
    else:
        composed.replace(final)
    progress.within("render", 1.0)

    # ---------------------------------------------------------------------- 8. QC
    progress.within("qc", 0.3)
    # Intro/outro cards are real footage and add to the wall-clock duration, so
    # the QC duration check must expect them or it would flag a correct render.
    intro_seconds = 2.6 if tpl.intro_card else 0.0
    outro_seconds = 2.2 if tpl.outro_card else 0.0
    expected_seconds = round(total_seconds + intro_seconds + outro_seconds, 3)
    report = quality_check(
        final,
        width=width,
        height=height,
        expected_seconds=expected_seconds,
        fps=config.RENDER_FPS,
        voice=req.voice,
        cue_count=len(cues),
        aspect=req.aspect,
        resolution=req.resolution,
    )
    report["scene_count"] = len(nodes)
    report["voice_engine"] = voice_engine
    report["storyboard"] = {
        "id": storyboard_id,
        "version": storyboard_version,
        "source": storyboard_source,
        "generator": board.generator,
        "model": board.model,
    }
    report["subtitles"] = readability
    report["captions_mode"] = caption_mode
    report["transition"] = transition_mode
    report["template"] = {"key": tpl.key, "label": tpl.label, "note": tpl.note}
    report["intro_card"] = tpl.intro_card
    report["outro_card"] = tpl.outro_card
    report["letterbox"] = tpl.letterbox
    report["mode"] = req.mode
    report["classification"] = "AI-assisted motion graphics"
    report["native_generative_video"] = False
    if req.voice != "none":
        report["voice_note"] = (
            "Narration timing derived from measured audio length; "
            "not word-level forced alignment."
        )
    if not readability["passed"]:
        report["warnings"].append("Some caption cues exceed the readability budget")
    report["passed"] = all(report["checks"].values())
    (workdir / "qc.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    progress.within("qc", 1.0)

    # ---------------------------------------------------------------- 9. finalise
    progress.within("finalize", 0.2)
    manifest = {
        "job_id": job_id,
        "attempt": attempt,
        "title": board.meta.title,
        "mode": req.mode,
        "classification": "AI-assisted motion graphics",
        "native_generative_video": False,
        "resolution": {"width": width, "height": height, "aspect": req.aspect, "label": req.resolution},
        "duration_seconds": report["duration"],
        "scene_count": len(nodes),
        "voice": req.voice,
        "voice_engine": voice_engine,
        "theme": theme_name,
        "template": tpl.key,
        "template_label": tpl.label,
        "transition": transition_mode,
        "caption_mode": caption_mode,
        "storyboard": {"id": storyboard_id, "version": storyboard_version, "source": storyboard_source},
        "assets": [
            {
                "asset_id": n.asset_id,
                "license": n.asset_license,
                "kind": n.kind,
            }
            for n in nodes
            if n.asset_id
        ],
        "sources": [s.model_dump() for s in board.sources],
        "artifacts": ["video.mp4", "plan.json", "qc.json", "captions.srt", "captions.vtt", "captions.ass"],
        "created": time.time(),
        "elapsed_seconds": round(time.time() - started, 2),
        "render_seconds": round(time.time() - started, 2),
    }
    (workdir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Housekeeping: drop intermediates, keep the deliverables.
    keep = {"video.mp4", "plan.json", "qc.json", "captions.srt", "captions.vtt",
            "captions.ass", "manifest.json", "storyboard.json"}
    for path in list(workdir.iterdir()):
        if path.is_file() and path.name not in keep:
            path.unlink(missing_ok=True)
        elif path.is_dir() and path.name.startswith(("voice-",)):
            shutil.rmtree(path, ignore_errors=True)
    for path in list(workdir.glob("scene-*.png")):
        path.unlink(missing_ok=True)
    progress.within("finalize", 1.0)
    return manifest
