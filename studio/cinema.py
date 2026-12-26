"""Cinematography helpers: grade, framing, title cards and data charts.

Everything here draws with Pillow on generated frames. Nothing is stock footage
and nothing is downloaded, so provenance is always "original:procedural".

These are deliberately *look* functions, not quality claims: applying a vignette
does not make a render cinematic, and the docs say so.
"""
from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

# --------------------------------------------------------------------------
# Colour helpers (kept local so render.py has no import cycle with this module)
# --------------------------------------------------------------------------


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _blend(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


# --------------------------------------------------------------------------
# Grade
# --------------------------------------------------------------------------


def letterbox(image: Image.Image, *, ratio: float = 2.39) -> Image.Image:
    """Overlay hard black bars to reach a cinematic aspect inside the frame.

    The content is *not* cropped; bars cover it. That keeps the safe area of the
    underlying layout intact while giving the cinematic frame shape.
    """
    width, height = image.size
    target_height = int(round(width / ratio))
    if target_height >= height:
        return image
    bar = (height - target_height) // 2
    if bar <= 0:
        return image
    canvas = image.convert("RGB")
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, width, bar), fill=(0, 0, 0))
    draw.rectangle((0, height - bar, width, height), fill=(0, 0, 0))
    return canvas


def vignette(image: Image.Image, strength: float = 0.5) -> Image.Image:
    """Radial darkening. ``strength`` 0 disables it.

    The mask is flat inside 55% of the radius, so the centre and the text band
    stay at full brightness and only the corners darken.
    """
    if strength <= 0:
        return image
    width, height = image.size
    # Build a small radial mask and upscale it: far cheaper than per-pixel work.
    size = 256
    mask = Image.new("L", (size, size), 0)
    pixels = mask.load()
    cx = cy = size / 2.0
    max_r = math.hypot(cx, cy)
    for y in range(size):
        for x in range(size):
            r = math.hypot(x - cx, y - cy) / max_r
            value = int(255 * min(1.0, max(0.0, (r - 0.55) / 0.45)) ** 1.4 * strength)
            pixels[x, y] = value
    mask = mask.resize((width, height), Image.BILINEAR)
    dark = Image.new("RGB", (width, height), (0, 0, 0))
    return Image.composite(dark, image.convert("RGB"), mask)


def grain(image: Image.Image, amount: float = 0.2, *, seed: int = 0) -> Image.Image:
    """Additive monochrome noise. Deterministic for a given seed.

    The noise field is centred on zero (±``amount``), so a flat mid-grey input
    stays mid-grey on average. A naive ``ImageChops.add`` with a negative offset
    clamps every dark pixel to black and destroys the frame, so the arithmetic
    is done on the pixel values directly and clamped per channel.
    """
    if amount <= 0:
        return image
    width, height = image.size
    # Noise at half resolution then upscaled: matches film grain scale and keeps
    # the cost low on large frames.
    small = Image.new("L", (max(1, width // 2), max(1, height // 2)))
    rng = random.Random(seed)
    small.putdata([rng.randrange(256) for _ in range(small.width * small.height)])
    noise = small.resize((width, height), Image.BILINEAR)

    base = image.convert("RGB")
    delta = list(noise.point(lambda v: int((v - 128) * amount)).getdata())
    result = Image.new("RGB", (width, height))
    result.putdata(
        [
            (
                max(0, min(255, pixel[0] + d)),
                max(0, min(255, pixel[1] + d)),
                max(0, min(255, pixel[2] + d)),
            )
            for pixel, d in zip(base.getdata(), delta)
        ]
    )
    return result


def grade(
    image: Image.Image,
    *,
    vignette_strength: float = 0.0,
    grain_amount: float = 0.0,
    seed: int = 0,
) -> Image.Image:
    """Apply vignette then grain. Order matters: grain sits on top of the vignette."""
    out = vignette(image, vignette_strength) if vignette_strength else image.convert("RGB")
    if grain_amount:
        out = grain(out, grain_amount, seed=seed)
    return out


# --------------------------------------------------------------------------
# Data visualisation
# --------------------------------------------------------------------------


def draw_bars(
    path: Path,
    *,
    points: list[dict],
    width: int,
    height: int,
    palette: dict,
    title: str = "",
    unit: str = "",
    reveal: float = 1.0,
) -> Path:
    """Render horizontal bars. ``reveal`` in 0..1 scales every bar from zero.

    ``points`` is ``[{"label": str, "value": float}]`` already validated by the
    storyboard schema, so no parsing happens here.
    """
    from .render import draw_block, font, wrap

    bg = _rgb(palette["bg"])
    panel = _rgb(palette["panel"])
    accent = _rgb(palette["accent"])
    fg = _rgb(palette["fg"])
    muted = _rgb(palette["muted"])

    canvas = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(canvas)
    unit_px = min(width, height)
    margin = int(unit_px * 0.06)
    radius = int(unit_px * 0.03)
    draw.rounded_rectangle(
        (margin, margin, width - margin, height - margin), radius=radius, fill=panel
    )

    pad = int(unit_px * 0.05)
    x = margin + pad
    inner = width - 2 * margin - 2 * pad
    y = margin + pad

    if title:
        f = font(int(unit_px * 0.032), bold=True)
        for line in wrap(draw, title, f, inner)[:2]:
            draw.text((x, y), line, font=f, fill=muted)
            y += int(unit_px * 0.042)
    y += int(unit_px * 0.03)

    if not points:
        return canvas

    top = y
    # Burned subtitles sit near the bottom of the frame. Reserve room so bars
    # never run underneath them, which would make both the chart and the
    # caption unreadable.
    caption_reserve = int(unit_px * 0.14)
    bottom = height - margin - pad - caption_reserve
    usable = max(40, bottom - top)
    rows = len(points)
    row_h = usable / rows
    bar_h = int(row_h * 0.52)
    label_w = int(inner * 0.30)
    value_w = int(inner * 0.20)
    track_x = x + label_w
    track_w = inner - label_w - value_w
    peak = max((float(p["value"]) for p in points), default=0.0) or 1.0

    reveal = max(0.0, min(1.0, reveal))
    label_font = font(int(unit_px * 0.026), bold=True)
    value_font = font(int(unit_px * 0.026))

    for index, point in enumerate(points):
        cy = top + row_h * index + row_h / 2
        label = str(point["label"])[:32]
        draw.text((x, cy), label, font=label_font, fill=fg, anchor="lm")
        # Track
        draw.rounded_rectangle(
            (track_x, cy - bar_h / 2, track_x + track_w, cy + bar_h / 2),
            radius=bar_h // 2, fill=_blend(panel, bg, 0.35),
        )
        # Bar: eased reveal so it does not look mechanical.
        eased = 1 - (1 - reveal) ** 3
        frac = (float(point["value"]) / peak) * eased
        bar_w = max(0, int(track_w * frac))
        if bar_w > 2:
            colour = _blend(accent, fg, 0.15 * (index % 2))
            draw.rounded_rectangle(
                (track_x, cy - bar_h / 2, track_x + bar_w, cy + bar_h / 2),
                radius=bar_h // 2, fill=colour,
            )
        value_text = f"{float(point['value']):,.0f}{unit}"
        draw.text(
            (width - margin - pad, cy), value_text, font=value_font, fill=fg, anchor="rm"
        )

    canvas.save(path, "PNG")
    return path


# --------------------------------------------------------------------------
# Title cards
# --------------------------------------------------------------------------


def title_card(
    path: Path,
    *,
    title: str,
    subtitle: str,
    width: int,
    height: int,
    palette: dict,
    fade: float = 1.0,
) -> Path:
    """Opening / closing card: centred title on a soft field, optional fade-in."""
    from .render import draw_block, font

    bg = _rgb(palette["bg"])
    accent = _rgb(palette["accent"])
    fg = _rgb(palette["fg"])
    muted = _rgb(palette["muted"])

    canvas = Image.new("RGB", (width, height), bg)
    # Soft radial highlight behind the type.
    glow = Image.new("RGB", (width, height), bg)
    gdraw = ImageDraw.Draw(glow)
    unit_px = min(width, height)
    r = int(unit_px * 0.55)
    cx, cy = width // 2, height // 2
    gdraw.ellipse(
        (cx - r, cy - r, cx + r, cy + r),
        fill=tuple(min(255, c + 14) for c in bg),
    )
    canvas = Image.blend(canvas, glow.filter(ImageFilter.GaussianBlur(int(unit_px * 0.12))), 0.85)
    draw = ImageDraw.Draw(canvas)

    f = font(int(unit_px * 0.058), bold=True)
    from .render import wrap

    lines = wrap(draw, title, f, int(width * 0.72))
    step = int(unit_px * 0.075)
    total = step * len(lines)
    y = height // 2 - total // 2 - int(unit_px * 0.02)
    for line in lines:
        draw.text((width // 2, y), line, font=f, fill=fg, anchor="ma")
        y += step

    if subtitle:
        draw.text(
            (width // 2, y + int(unit_px * 0.03)), subtitle[:90],
            font=font(int(unit_px * 0.026)), fill=muted, anchor="ma",
        )

    # Accent rule
    bar_w = int(width * 0.16)
    draw.line(
        (width // 2 - bar_w, height // 2 + total // 2 + int(unit_px * 0.02),
         width // 2 + bar_w, height // 2 + total // 2 + int(unit_px * 0.02)),
        fill=accent, width=max(3, int(unit_px * 0.004)),
    )

    if fade < 1.0:
        black = Image.new("RGB", (width, height), (0, 0, 0))
        canvas = Image.blend(black, canvas, max(0.0, min(1.0, fade)))

    canvas.save(path, "PNG")
    return path


def lower_third(
    path: Path,
    *,
    title: str,
    subtitle: str,
    width: int,
    height: int,
    palette: dict,
) -> Path:
    """Transparent overlay carrying a lower-third caption block."""
    from .render import draw_block, font, wrap

    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    unit_px = min(width, height)
    margin = int(unit_px * 0.06)
    pad = int(unit_px * 0.028)
    panel_w = int(width * 0.62)

    f = font(int(unit_px * 0.030), bold=True)
    lines = wrap(draw, title, f, panel_w - pad * 2)[:2]
    sub_f = font(int(unit_px * 0.022))
    sub_lines = wrap(draw, subtitle, sub_f, panel_w - pad * 2)[:1] if subtitle else []

    block_h = pad * 2 + len(lines) * int(unit_px * 0.038)
    if sub_lines:
        block_h += int(unit_px * 0.030)
    top = height - margin - int(unit_px * 0.10) - block_h

    draw.rectangle((margin, top, margin + panel_w, top + block_h), fill=(*_rgb(palette["bg"]), 220))
    draw.rectangle(
        (margin, top, margin + int(unit_px * 0.006), top + block_h),
        fill=_rgb(palette["accent"]),
    )

    y = top + pad
    for line in lines:
        draw.text((margin + pad, y), line, font=f, fill=_rgb(palette["fg"]))
        y += int(unit_px * 0.038)
    for line in sub_lines:
        draw.text((margin + pad, y), line, font=sub_f, fill=_rgb(palette["muted"]))
    canvas.save(path, "PNG")
    return path
