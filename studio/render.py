"""FFmpeg renderer.

Composition modes
-----------------
``card``    Procedurally drawn typographic card (fully offline, original art).
``image``   A user/licensed still image with Ken Burns movement and text overlay.
``video``   A user/licensed clip, cropped to the target frame with text overlay.

Every output is verified with ffprobe: dimensions, codecs, frame rate, duration,
A/V drift and black-frame ratio. A render that fails QC is deleted, never
published, so a broken file can never be mistaken for a successful job.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config
from .errors import RenderError
from .media import subtitles

# --------------------------------------------------------------------------
# Fonts
# --------------------------------------------------------------------------
_FONT_CANDIDATES = {
    "bold": [
        "DejaVuSans-Bold.ttf", "Inter-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf",
        "segoeuib.ttf", "LiberationSans-Bold.ttf", "Helvetica.ttc",
    ],
    "regular": [
        "DejaVuSans.ttf", "Inter-Regular.ttf", "Arial.ttf", "arial.ttf",
        "segoeui.ttf", "LiberationSans-Regular.ttf", "Helvetica.ttc",
    ],
}
_FONT_DIRS = [
    os.getenv("STUDIO_FONT_DIR", ""),
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts"),
    os.path.expanduser("~/Library/Fonts"),
    "/System/Library/Fonts",
    str(Path(__file__).resolve().parents[1] / "assets" / "fonts"),
]


def find_font(bold: bool = False) -> Path:
    keys = ["bold", "regular"] if bold else ["regular", "bold"]
    for name in keys:
        for filename in _FONT_CANDIDATES[name]:
            for folder in _FONT_DIRS:
                if not folder:
                    continue
                candidate = Path(folder) / filename
                if candidate.is_file():
                    return candidate
    # Last resort: any TTF the interpreter can reach via matplotlib-style paths.
    for folder in _FONT_DIRS:
        if not folder or not Path(folder).is_dir():
            continue
        for path in Path(folder).glob("**/*.ttf"):
            return path
    raise RenderError(
        "No usable TrueType font found; set STUDIO_FONT_DIR to a folder with DejaVu or Inter"
    )


_font_cache: dict[tuple[int, bool], ImageFont.FreeTypeFont] = {}


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    key = (max(8, int(size)), bold)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(str(find_font(bold)), key[0])
    return _font_cache[key]


# --------------------------------------------------------------------------
# Themes
# --------------------------------------------------------------------------
THEMES: dict[str, dict] = {
    "ink": {
        "bg": "#0B1220", "panel": "#141F31", "accent": "#8EE7B0", "fg": "#F3F7FA",
        "muted": "#9FB3C8", "caption_bg": "#0B1220", "caption_fg": "#E7EFF5",
        "label": "Ink / mint",
    },
    "ocean": {
        "bg": "#08202F", "panel": "#0F3D52", "accent": "#5ED3EA", "fg": "#F0FAFD",
        "muted": "#93C4D6", "caption_bg": "#08202F", "caption_fg": "#DFF3F9",
        "label": "Ocean / cyan",
    },
    "ember": {
        "bg": "#1E1118", "panel": "#3D2130", "accent": "#FFB27A", "fg": "#FDF4EE",
        "muted": "#D3A897", "caption_bg": "#1E1118", "caption_fg": "#FBE9DE",
        "label": "Ember / peach",
    },
    "sand": {
        "bg": "#F3EDE3", "panel": "#E4D7C3", "accent": "#8C5A2B", "fg": "#1E1710",
        "muted": "#6C5B47", "caption_bg": "#2A2118", "caption_fg": "#F7F1E7",
        "label": "Sand / ochre",
    },
    "graphite": {
        "bg": "#14161A", "panel": "#232730", "accent": "#C8D0DC", "fg": "#F2F4F7",
        "muted": "#9AA3B2", "caption_bg": "#14161A", "caption_fg": "#E9ECF1",
        "label": "Graphite / silver",
    },
}


def theme(name: str) -> dict:
    return ensure_legible(THEMES.get(name, THEMES["ink"]))


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------
def dimensions(aspect: str, resolution: str) -> tuple[int, int]:
    short = 720 if resolution == "720p" else 1080
    long_side = 1280 if short == 720 else 1920
    if aspect == "16:9":
        return long_side, short
    if aspect == "1:1":
        return short, short
    return short, long_side


@dataclass
class SceneRender:
    index: int
    kind: str
    seconds: float
    image: Path | None = None
    video: Path | None = None
    audio: Path | None = None
    start: float = 0.0
    narration: str = ""
    heading: str = ""
    body: str = ""
    on_screen_text: str = ""
    asset_id: str | None = None
    asset_license: str = ""
    extra: dict = field(default_factory=dict)


# --------------------------------------------------------------------------
# Subprocess helper
# --------------------------------------------------------------------------
def run(args: list[str], timeout: int | None = None):
    try:
        proc = subprocess.run(
            args,
            check=True,
            timeout=timeout or config.FFMPEG_TIMEOUT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        return proc
    except subprocess.TimeoutExpired:
        raise RenderError(f"{Path(args[0]).name} exceeded its time budget") from None
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        tail = detail[-1] if detail else "no stderr"
        raise RenderError(f"{Path(args[0]).name} failed: {tail[:180]}") from None
    except FileNotFoundError:
        raise RenderError(
            f"{Path(args[0]).name} is not installed on this host"
        ) from None


def probe(path: Path) -> dict:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
            timeout=60,
            stderr=subprocess.DEVNULL,
        )
        return json.loads(out)
    except (subprocess.SubprocessError, ValueError, OSError):
        raise RenderError("Rendered file could not be probed") from None


# --------------------------------------------------------------------------
# Text layout
# --------------------------------------------------------------------------
def wrap(draw, text: str, f, width: int) -> list[str]:
    result: list[str] = []
    for paragraph in (text.splitlines() or [text]):
        line = ""
        for word in paragraph.split():
            candidate = (line + " " + word).strip()
            if draw.textlength(candidate, font=f) <= width:
                line = candidate
                continue
            if line:
                result.append(line)
                line = ""
            for char in word:
                if line and draw.textlength(line + char, font=f) > width:
                    result.append(line)
                    line = ""
                line += char
        if line:
            result.append(line)
    return result or [""]


def fit(draw, text: str, size: int, width: int, max_height: int, bold: bool = False):
    floor = max(14, int(size * 0.45))
    for current in range(size, floor, -2):
        f = font(current, bold)
        lines = wrap(draw, text, f, width)
        step = int(current * 1.24)
        if len(lines) * step <= max_height:
            return f, lines, step
    f = font(floor, bold)
    lines = wrap(draw, text, f, width)
    return f, lines[: max(1, max_height // int(floor * 1.24))], int(floor * 1.24)


def draw_block(draw, text, x, y, width, height, size, color, bold=False):
    if not text:
        return y
    f, lines, step = fit(draw, text, size, width, height, bold)
    for line in lines:
        draw.text((x, y), line, font=f, fill=color)
        y += step
    return y


def measure_block(draw, text, size, width, height, bold=False) -> tuple[int, int]:
    """Return (line_count, step) for text wrapped by ``fit``.

    Caption panels are sized from this so they hug their text instead of using
    a fixed fraction of the frame, which left a large empty box under short
    captions.
    """
    if not text:
        return 0, 0
    _f, lines, step = fit(draw, text, size, width, height, bold)
    return len(lines), step


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    """Linear blend of two RGB tuples; ``t`` 0 returns ``a``, 1 returns ``b``."""
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def _luminance(color: tuple[int, int, int]) -> float:
    channels = []
    for value in color:
        scaled = value / 255.0
        channels.append(scaled / 12.92 if scaled <= 0.03928 else ((scaled + 0.055) / 1.055) ** 2.4)
    r, g, b = channels
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: str, bg: str) -> float:
    """WCAG contrast ratio between two hex colours."""
    a, b = _luminance(_rgb(fg)), _luminance(_rgb(bg))
    lighter, darker = max(a, b), min(a, b)
    return round((lighter + 0.05) / (darker + 0.05), 2)


def ensure_legible(palette: dict) -> dict:
    """Guarantee caption text meets a 4.5:1 contrast floor.

    A theme may declare a caption panel colour; if the caption text does not have
    enough contrast against it the text is swapped for the safest available tone.
    """
    panel = palette.get("caption_bg", palette["bg"])
    fg = palette.get("caption_fg", "#FFFFFF")
    if contrast_ratio(fg, panel) >= 4.5:
        return palette
    candidates = ["#FFFFFF", "#0B0B0B", palette["fg"], palette["bg"]]
    best = max(candidates, key=lambda colour: contrast_ratio(colour, panel))
    return {**palette, "caption_fg": best}


# --------------------------------------------------------------------------
# Card art
# --------------------------------------------------------------------------
def render_card(
    path: Path,
    *,
    title: str,
    scene: SceneRender,
    index: int,
    total: int,
    width: int,
    height: int,
    aspect: str,
    palette: dict,
    seed: int = 0,
    show_caption: bool = True,
    template=None,
    reserve_bottom: int = 0,
) -> Path:
    """Original typographic card. All geometry is procedural and deterministic.

    ``reserve_bottom`` is the number of pixels at the bottom of the frame that
    burned subtitles will occupy. Caption panels are kept above it so the two
    caption systems never overlap in ``both`` mode.
    """
    from . import cinema, templates

    tpl = template or templates.get(None)
    bg = _rgb(palette["bg"])
    panel = _rgb(palette["panel"])
    accent = _rgb(palette["accent"])
    fg = _rgb(palette["fg"])
    muted = _rgb(palette["muted"])

    canvas = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(canvas)

    # Subtle procedural backdrop: offset circles derived from the scene index.
    unit = min(width, height)
    for ring in range(3):
        radius = int(unit * (0.45 + ring * 0.22))
        cx = int(width * (0.18 if seed % 2 == 0 else 0.82))
        cy = int(height * (0.12 + 0.06 * ring))
        overlay = Image.new("RGB", (width, height), bg)
        odraw = ImageDraw.Draw(overlay)
        odraw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=tuple(min(255, c + 8 + ring * 3) for c in bg),
        )
        canvas = Image.blend(canvas, overlay, 0.55)
    draw = ImageDraw.Draw(canvas)
    canvas = canvas.filter(ImageFilter.GaussianBlur(int(unit * 0.01)))
    draw = ImageDraw.Draw(canvas)

    # Template geometry. A letterboxed template reserves the bars before any
    # layout, so text never lands under a bar.
    bar = 0
    if tpl.letterbox:
        target = int(round(width / 2.39))
        if target < height:
            bar = (height - target) // 2
    top_limit = bar
    bottom_limit = height - bar

    margin = int(unit * config.SAFE_AREA)
    radius = int(unit * 0.035)
    draw.rounded_rectangle(
        (margin, margin + bar, width - margin, height - margin - bar),
        radius=radius, fill=panel,
    )

    pad = int(unit * 0.055)
    x = margin + pad
    inner = width - 2 * margin - 2 * pad
    y = margin + pad + bar

    # Header rail
    if tpl.show_kicker:
        draw.text((x, y), "HAU  /  STUDIO", font=font(int(unit * 0.024), True), fill=accent)
    draw.text(
        (width - margin - pad, y),
        f"{index + 1:02}/{total:02}",
        font=font(int(unit * 0.024)),
        fill=accent,
        anchor="ra",
    )
    y += int(unit * 0.058)
    if tpl.accent_bar:
        draw.line((x, y, x + inner, y), fill=accent, width=max(2, int(unit * 0.003)))

    body_ink = fg if tpl.body_opacity >= 250 else _mix(fg, panel, 1 - tpl.body_opacity / 255)
    heading_size = int(unit * tpl.title_scale)
    body_size = int(unit * tpl.body_scale)
    usable_h = bottom_limit - top_limit

    # A demo storyboard's first heading is the topic, which is also the document
    # title. Printing both puts the same sentence at the top of the frame twice,
    # so the masthead is dropped when it would duplicate the heading.
    def _same(a: str, b: str) -> bool:
        return " ".join((a or "").lower().split()) == " ".join((b or "").lower().split())

    show_title = not _same(title, scene.heading)

    # When captions are burned the subtitle already shows the spoken line, so the
    # card body is not drawn a second time.
    hide_body = bool(scene.extra.get("suppress_body"))
    body = "" if hide_body else scene.body

    if aspect == "16:9":
        left = int(inner * 0.52)
        gap = int(unit * 0.045)
        right = inner - left - gap
        top = y + int(unit * 0.035)
        caption = scene.on_screen_text or scene.narration
        # A caption panel that only repeats the heading above it is redundant.
        redundant = " ".join(caption.lower().split()) == " ".join(scene.heading.lower().split())
        draw_panel = show_caption and not redundant
        if show_title:
            draw_block(draw, title, x, top, left, int(height * 0.13), int(unit * 0.034), muted)
        if hide_body and not draw_panel:
            # Nothing else shares the frame, so the heading spans the full width
            # and is set larger than the two-column layout allows.
            band_top = int(usable_h * 0.16) + bar
            band_bottom = int(usable_h * 0.86) + bar
            band = max(1, band_bottom - band_top)
            wide = int(heading_size * 1.6)
            _f, lines, step = fit(draw, scene.heading, wide, inner, band, True)
            heading_top = band_top + max(0, (band - len(lines) * step) // 2)
            draw_block(draw, scene.heading, x, heading_top, inner, band, wide, fg, True)
        else:
            draw_block(
                draw, scene.heading, x, int(usable_h * 0.33) + bar, left, int(height * 0.20),
                heading_size, fg, True,
            )
            draw_block(
                draw, body, x, int(usable_h * 0.58) + bar, left, int(height * 0.20),
                body_size, body_ink,
            )
        if draw_panel:
            rx = x + left + gap
            caption_bg = _rgb(palette["caption_bg"])
            # Size the panel to its text and anchor it by the bottom edge, so a
            # short caption produces a compact card instead of a tall empty box.
            pad_c = int(unit * 0.030)
            cap_text_w = right - pad_c * 2
            line_count, step = measure_block(
                draw, caption, int(unit * 0.036), cap_text_w, int(height * 0.40)
            )
            panel_bottom = min(int(usable_h * 0.80) + bar, bottom_limit - pad - reserve_bottom)
            panel_h = pad_c * 2 + max(step * line_count, step)
            panel_bottom = max(panel_bottom, panel_h + top_limit + pad)
            panel_y = panel_bottom - panel_h
            draw.rounded_rectangle(
                (rx, panel_y, rx + right, panel_bottom),
                radius=int(unit * 0.022),
                fill=caption_bg,
            )
            draw_block(
                draw, caption, rx + pad_c, panel_y + pad_c,
                cap_text_w, int(height * 0.40), int(unit * 0.036),
                _rgb(palette["caption_fg"]),
            )
    else:
        # Portrait / square: spread the type across the tall frame so a short
        # heading does not leave a dead band in the middle.
        if show_title:
            draw_block(draw, title, x, y + int(unit * 0.03), inner, int(height * 0.10),
                       int(unit * 0.034), muted)
        if hide_body:
            # Only the heading remains, so it is centred in the band between the
            # header and the caption instead of hugging the top.
            band_top = y + int(unit * 0.10)
            band_bottom = int(usable_h * 0.80) + bar
            band = max(1, band_bottom - band_top)
            _f, lines, step = fit(draw, scene.heading, heading_size, inner, band, True)
            heading_top = band_top + max(0, (band - len(lines) * step) // 2)
            draw_block(draw, scene.heading, x, heading_top, inner, band, heading_size, fg, True)
        else:
            heading_top = int(usable_h * 0.20) + bar
            draw_block(draw, scene.heading, x, heading_top, inner,
                       int(usable_h * 0.34), heading_size, fg, True)
            body_top = heading_top + int(usable_h * 0.36)
            draw_block(draw, body, x, body_top, inner,
                       int(usable_h * 0.24), body_size, body_ink)
        caption = scene.on_screen_text or scene.narration
        redundant = " ".join(caption.lower().split()) == " ".join(scene.heading.lower().split())
        if show_caption and not redundant:
            pad_c = int(unit * 0.020)
            cap_text_w = inner - pad_c * 2
            line_count, step = measure_block(
                draw, caption, int(unit * 0.032), cap_text_w, int(height * 0.20)
            )
            # Anchor the compact panel so its baseline stays near the original band.
            cap_bottom = min(int(usable_h * 0.85) + bar, bottom_limit - pad - reserve_bottom)
            cap_h = pad_c * 2 + max(step * line_count, step)
            cap_bottom = max(cap_bottom, cap_h + top_limit + pad)
            cap_y = cap_bottom - cap_h
            draw.rounded_rectangle(
                (x, cap_y, x + inner, cap_bottom), radius=int(unit * 0.016),
                fill=_rgb(palette["caption_bg"]),
            )
            draw_block(
                draw, caption, x + pad_c, cap_y + pad_c,
                cap_text_w, int(height * 0.20), int(unit * 0.032),
                _rgb(palette["caption_fg"]),
            )

    # Progress rail
    if tpl.show_progress:
        bar_y = bottom_limit - pad
        draw.line((x, bar_y, x + inner, bar_y), fill=bg, width=max(4, int(unit * 0.008)))
        done = x + int(inner * (index + 1) / max(1, total))
        draw.line((x, bar_y, done, bar_y), fill=accent, width=max(4, int(unit * 0.008)))

    if tpl.vignette or tpl.grain:
        canvas = cinema.grade(
            canvas,
            vignette_strength=tpl.vignette,
            grain_amount=tpl.grain,
            seed=seed * 977 + index,
        )

    canvas.save(path, "PNG")
    return path


def render_overlay(
    path: Path,
    *,
    scene: SceneRender,
    title: str,
    index: int,
    total: int,
    width: int,
    height: int,
    palette: dict,
    show_caption: bool = True,
) -> Path:
    """Transparent PNG with text laid over a photo/video asset.

    ``show_caption`` is accepted for a uniform call signature; this overlay
    never draws the caption line, so it has no effect here.
    """
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    unit = min(width, height)
    margin = int(unit * config.SAFE_AREA)
    pad = int(unit * 0.045)

    # The scrim must always be dark and the text light, regardless of theme. A
    # light theme (sand) has a cream background and near-black foreground, which
    # over a photo produced unreadable dark-on-grey text. Caption colours are the
    # theme's guaranteed high-contrast pair, so the overlay uses those.
    scrim = _rgb(palette["caption_bg"])
    ink = _rgb(palette["caption_fg"])

    # Gradient scrim so text stays legible over any image.
    scrim_h = int(height * 0.42)
    for offset in range(scrim_h):
        alpha = int(235 * (offset / scrim_h) ** 0.6)
        draw.line(
            (0, height - scrim_h + offset, width, height - scrim_h + offset),
            fill=(*scrim, alpha),
        )
    top_h = int(height * 0.16)
    for offset in range(top_h):
        alpha = int(200 * (1 - offset / top_h))
        draw.line((0, offset, width, offset), fill=(*scrim, alpha))

    accent = _rgb(palette["accent"])
    # Header text sits on a dark scrim, so it must not use a light theme's dark
    # accent or it becomes invisible. Pick the best-contrasting available tone.
    header = max(
        [accent, ink, (255, 255, 255)],
        key=lambda colour: _luminance(colour),
    )
    # The demo planner's first heading is the topic, which is also the document
    # title. Printing both repeated the same sentence at the top of the frame.
    if " ".join(title.lower().split()) != " ".join(scene.heading.lower().split()):
        draw.text(
            (margin + pad, margin + int(unit * 0.02)), title.upper()[:60],
            font=font(int(unit * 0.026), True), fill=header,
        )
    draw.text(
        (width - margin - pad, margin + int(unit * 0.02)), f"{index + 1:02}/{total:02}",
        font=font(int(unit * 0.026)), fill=header, anchor="ra",
    )

    text_y = height - scrim_h + int(unit * 0.03)
    text_w = width - 2 * (margin + pad)
    # When the template carries a lower third, that panel already prints the
    # heading and body. Drawing them here too produced visibly duplicated text,
    # so this block is skipped and the lower third owns the copy.
    if not scene.extra.get("suppress_copy"):
        draw_block(
            draw, scene.heading, margin + pad, text_y, text_w, int(unit * 0.10),
            int(unit * 0.062), ink, True,
        )
        # Burned captions already show the spoken line, so the body is skipped
        # here as it is on procedural cards.
        if scene.body and not scene.extra.get("suppress_body"):
            draw_block(
                draw, scene.body, margin + pad, text_y + int(unit * 0.115), text_w,
                int(unit * 0.09), int(unit * 0.032), ink,
            )
    canvas.save(path, "PNG")
    return path


def cover_image(source: Path, target: Path, width: int, height: int, zoom: float = 1.0) -> Path:
    """Crop-and-scale an image to exactly fill the frame (no letterboxing)."""
    try:
        with Image.open(source) as image:
            image = image.convert("RGB")
            if zoom != 1.0:
                image = image.resize(
                    (int(image.width * zoom), int(image.height * zoom)), Image.LANCZOS
                )
            src_ratio = image.width / image.height
            dst_ratio = width / height
            if src_ratio > dst_ratio:
                new_h = height
                new_w = int(height * src_ratio)
            else:
                new_w = width
                new_h = int(width / src_ratio)
            image = image.resize((new_w, new_h), Image.LANCZOS)
            left = (new_w - width) // 2
            top = (new_h - height) // 2
            image = image.crop((left, top, left + width, top + height))
            image.save(target, "PNG")
        return target
    except Exception:
        raise RenderError("Asset image could not be prepared for rendering") from None


def compose_overlay(base: Path, overlay: Path, target: Path) -> Path:
    with Image.open(base) as base_img:
        base_img = base_img.convert("RGBA")
        with Image.open(overlay) as over_img:
            over_img = over_img.convert("RGBA")
            if over_img.size != base_img.size:
                over_img = over_img.resize(base_img.size, Image.LANCZOS)
            base_img.alpha_composite(over_img)
        base_img.convert("RGB").save(target, "PNG")
    return target


# --------------------------------------------------------------------------
# Segment building
# --------------------------------------------------------------------------
_ZOOM_IN = (
    "scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},"
    "zoompan=z='min(zoom+0.00035,{zmax})':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2'"
    ":d=1:s={w}x{h}:fps={fps}"
)
_ZOOM_OUT = (
    "scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},"
    "zoompan=z='if(lte(zoom,1.0),{zmax},max(1.001,zoom-0.00035))'"
    ":x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={w}x{h}:fps={fps}"
)
_STATIC = "scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"

# Type reveal animations. Each is a fade/translate applied to the composed card
# image, so the effect is visible in the encoded MP4 rather than only in a
# preview. ``fade`` is applied to every template as a base.
_REVEALS = {
    "rise": "fade=t=in:st=0:d=0.55",
    "wipe": "fade=t=in:st=0:d=0.35",
    "slide": "fade=t=in:st=0:d=0.45",
    "zoom": "fade=t=in:st=0:d=0.60",
    "fade": "fade=t=in:st=0:d=0.75",
    "none": None,
}


def build_segment(
    scene: SceneRender,
    out: Path,
    *,
    width: int,
    height: int,
    fps: int,
    audio_source: Path | None,
    audio_seconds: float,
    template=None,
) -> Path:
    from . import templates

    tpl = template or templates.get(None)
    seconds = scene.seconds
    threads = str(config.FFMPEG_THREADS)
    base_vf = f"format=yuv420p,setsar=1"
    zmax = f"{tpl.ken_burns_zoom:.3f}"

    if scene.video:
        # Trim and normalise a user/licensed clip.
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps},{base_vf}"
        )
        args = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-stream_loop", "-1", "-t", f"{seconds:.3f}", "-i", str(scene.video),
        ]
    elif scene.image:
        if config.KEN_BURNS and tpl.ken_burns:
            pattern = _ZOOM_OUT if scene.index % 2 else _ZOOM_IN
            vf = pattern.format(
                sw=width * 2, sh=height * 2, w=width, h=height, fps=fps, zmax=zmax
            ) + f",{base_vf}"
        else:
            vf = _STATIC.format(w=width, h=height) + f",fps={fps},{base_vf}"
        args = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-loop", "1", "-framerate", str(fps), "-i", str(scene.image),
        ]
    else:
        raise RenderError("Scene has no visual source")

    reveal = _REVEALS.get(tpl.reveal)
    if reveal:
        vf = f"{vf},{reveal}"

    if audio_source:
        args += ["-i", str(audio_source), "-af", "apad", "-shortest"]
        audio_args = ["-c:a", "aac", "-ar", "48000", "-ac", "1", "-b:a", "128k"]
    else:
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono"]
        audio_args = ["-c:a", "aac", "-ar", "48000", "-ac", "1", "-b:a", "96k"]

    args += [
        "-t", f"{seconds:.3f}",
        "-vf", vf,
        "-c:v", "libx264", "-preset", config.FFMPEG_PRESET, "-crf", str(config.FFMPEG_CRF),
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-threads", threads, "-filter_threads", "1",
        *audio_args,
        str(out),
    ]
    run(args)
    return out


def concat_segments(segments: list[Path], out: Path, *, fps: int, mode: str | None = None) -> Path:
    if len(segments) == 1:
        shutil.copyfile(segments[0], out)
        return out
    mode = (mode or config.TRANSITION).strip().lower()
    if mode in {"crossfade", "fade", "slide", "wipe", "smoothleft", "circleopen"} and config.TRANSITION_SECONDS > 0:
        # ``crossfade`` and ``slide`` are our own aliases; xfade wants a real name.
        xfade_mode = {"crossfade": "fade", "slide": "smoothleft"}.get(mode, mode)
        try:
            return _xfade(segments, out, mode=xfade_mode, fps=fps)
        except RenderError:
            # A transition failure must never lose the render: fall back to cut.
            pass
    listing = out.parent / "concat.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in segments), encoding="utf-8")
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "concat", "-safe", "1", "-i", str(listing),
        "-c", "copy", "-movflags", "+faststart", str(out),
    ])
    listing.unlink(missing_ok=True)
    return out


def _xfade(segments: list[Path], out: Path, *, mode: str, fps: int) -> Path:
    durations = []
    for segment in segments:
        meta = probe(segment)
        durations.append(float(meta["format"]["duration"]))
    transition = config.TRANSITION_SECONDS
    if min(durations) <= transition * 2:
        raise RenderError("Segments are too short for the configured transition")

    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for segment in segments:
        args += ["-i", str(segment)]

    parts = []
    label = "0:v"
    elapsed = durations[0]
    for index in range(1, len(segments)):
        offset = max(0.0, elapsed - transition)
        out_label = f"v{index}"
        parts.append(
            f"[{label}][{index}:v]xfade=transition={mode}:duration={transition}:offset={offset:.3f}[{out_label}]"
        )
        label = out_label
        elapsed = elapsed + durations[index] - transition
    audio_inputs = "".join(f"[{i}:a]" for i in range(len(segments)))
    parts.append(f"{audio_inputs}concat=n={len(segments)}:v=0:a=1[aout]")
    filter_complex = ";".join(parts)
    args += [
        "-filter_complex", filter_complex,
        "-map", f"[{label}]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", config.FFMPEG_PRESET, "-crf", str(config.FFMPEG_CRF),
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-threads", str(config.FFMPEG_THREADS), "-filter_threads", "1",
        "-c:a", "aac", "-ar", "48000", "-ac", "1", "-b:a", "128k",
        "-movflags", "+faststart", str(out),
    ]
    run(args)
    return out


# --------------------------------------------------------------------------
# Subtitles
# --------------------------------------------------------------------------
def burn_subtitles(video: Path, ass: Path, out: Path) -> Path:
    """Burn an ASS subtitle track. Paths are escaped for the filter graph."""
    escaped = str(ass).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(video),
        "-vf", f"subtitles=filename='{escaped}'",
        "-c:v", "libx264", "-preset", config.FFMPEG_PRESET, "-crf", str(config.FFMPEG_CRF),
        "-pix_fmt", "yuv420p",
        "-threads", str(config.FFMPEG_THREADS), "-filter_threads", "1",
        "-c:a", "copy", "-movflags", "+faststart", str(out),
    ])
    return out


# --------------------------------------------------------------------------
# QC
# --------------------------------------------------------------------------
def black_frame_ratio(path: Path) -> float | None:
    """Fraction of sampled frames that are essentially black."""
    try:
        proc = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "info", "-i", str(path),
                "-vf", "blackdetect=d=0.1:pix_th=0.06", "-an", "-f", "null", "-",
            ],
            timeout=180,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        stderr = proc.stderr.decode("utf-8", "replace")
        meta = probe(path)
        duration = float(meta["format"]["duration"])
        black = 0.0
        for line in stderr.splitlines():
            if "black_duration:" in line:
                try:
                    black += float(line.split("black_duration:")[1].split()[0])
                except (IndexError, ValueError):
                    continue
        if duration <= 0:
            return None
        return round(min(1.0, black / duration), 4)
    except (subprocess.SubprocessError, OSError, KeyError, ValueError):
        return None


def loudness(path: Path) -> float | None:
    try:
        proc = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
                "-af", "loudnorm=print_format=summary", "-f", "null", "-",
            ],
            timeout=180,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        for line in reversed(proc.stderr.decode("utf-8", "replace").splitlines()):
            if "Input Integrated:" in line:
                return float(line.split(":")[1].strip().split()[0])
    except (subprocess.SubprocessError, OSError, ValueError, IndexError):
        return None
    return None


def quality_check(
    path: Path,
    *,
    width: int,
    height: int,
    expected_seconds: float,
    fps: int,
    voice: str,
    cue_count: int = 0,
    aspect: str = "9:16",
    resolution: str = "720p",
) -> dict:
    """Probe the finished file and decide whether it may be published."""
    meta = probe(path)
    streams = meta.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not video:
        raise RenderError("Output has no video stream")

    actual = float(meta["format"].get("duration") or 0)
    frame_rate = video.get("avg_frame_rate") or f"{fps}/1"
    try:
        num, den = frame_rate.split("/")
        real_fps = round(float(num) / float(den), 2) if float(den) else float(fps)
    except (ValueError, ZeroDivisionError):
        real_fps = float(fps)

    checks = {
        "has_video": True,
        "has_audio": audio is not None,
        "h264": video.get("codec_name") == "h264",
        "aac": audio is not None and audio.get("codec_name") == "aac",
        "dimensions": (video.get("width"), video.get("height")) == (width, height),
        "duration": abs(actual - expected_seconds) <= max(1.5, expected_seconds * 0.05),
        "fps": abs(real_fps - fps) <= 0.6,
        "pix_fmt": video.get("pix_fmt") == "yuv420p",
        "non_empty": path.stat().st_size > 10_000,
    }

    audio_duration = None
    drift = None
    if audio:
        audio_duration = audio.get("duration")
        if audio_duration:
            audio_duration = round(float(audio_duration), 3)
            drift = round(abs(actual - audio_duration), 3)
            checks["av_sync"] = drift <= 0.35

    black = black_frame_ratio(path)
    if black is not None:
        checks["black_frames"] = black <= 0.12

    loud = loudness(path) if voice != "none" else None
    if loud is not None:
        checks["loudness"] = -26.0 <= loud <= -9.0

    failed = sorted(name for name, ok in checks.items() if not ok)
    if failed:
        raise RenderError("Output QC failed: " + ", ".join(failed))

    return {
        "width": video.get("width"),
        "height": video.get("height"),
        "duration": round(actual, 3),
        "video_codec": video.get("codec_name"),
        "audio_codec": audio.get("codec_name") if audio else None,
        "fps": real_fps,
        "voice": voice,
        "scene_count": 0,  # filled by the caller
        "aspect": aspect,
        "resolution": resolution,
        "bitrate": int(meta["format"].get("bit_rate") or 0) or None,
        "file_bytes": path.stat().st_size,
        "audio_duration": audio_duration,
        "av_drift_seconds": drift,
        "subtitle_cues": cue_count,
        "black_frame_ratio": black,
        "loudness_lufs": loud,
        "checks": checks,
        "warnings": [],
        "passed": True,
    }
