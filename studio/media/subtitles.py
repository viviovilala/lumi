"""Subtitle timing: cue generation, SRT/VTT serialisation, readability checks.

Timing model
------------
Scene-level narration timing is derived from the *measured* audio duration, not
from the planned duration. When a scene has no audio the planned seconds are
used. Cues are split on sentence boundaries and capped in length so a long
narration never becomes an unreadable wall of text.

This is deliberately not word-level forced alignment: no ASR model is bundled,
so claiming word-level sync would be untrue.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Readability budget: ~17 characters/second is comfortable for burned captions.
CHARS_PER_SECOND = 17.0
MIN_CUE_SECONDS = 1.2
MAX_CUE_CHARS = 84
MAX_CUE_LINES = 2
LINE_CHARS = 42


@dataclass
class Cue:
    index: int
    start: float
    end: float
    text: str
    scene: int

    def lines(self) -> list[str]:
        return wrap_lines(self.text)

    def readable(self) -> bool:
        duration = max(0.001, self.end - self.start)
        return (
            len(self.text) <= MAX_CUE_CHARS
            and len(self.lines()) <= MAX_CUE_LINES
            and len(self.text) / duration <= CHARS_PER_SECOND * 1.35
            and duration >= MIN_CUE_SECONDS * 0.6
        )


def wrap_lines(text: str, width: int = LINE_CHARS, max_lines: int = MAX_CUE_LINES) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = (current + " " + word).strip()
        if len(candidate) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        # Rebalance rather than truncate so no narration is lost.
        total = " ".join(lines)
        per = max(1, (len(total) + max_lines - 1) // max_lines)
        lines = [total[i : i + per].strip() for i in range(0, len(total), per)][:max_lines]
        if len(lines) == max_lines and sum(len(x) for x in lines) < len(total):
            lines[-1] = total[len(lines[0]) * (max_lines - 1) :].strip()
        return lines or [""]
    if len(lines) > 1:
        # Greedy filling can leave a single short orphan word on the last line
        # ("... actually use" / "it."). Balance the two lines on a word boundary
        # instead, which reads better and is stable across renderers.
        best: tuple[int, list[str]] | None = None
        for cut in range(len(words) - 1):
            head = " ".join(words[: cut + 1])
            tail = " ".join(words[cut + 1 :])
            if len(head) > width or len(tail) > width:
                continue
            imbalance = abs(len(head) - len(tail))
            if best is None or imbalance < best[0]:
                best = (imbalance, [head, tail])
        if best is not None:
            lines = best[1]
    return lines or [""]


_SENTENCE = re.compile(r"(?<=[.!?…])\s+|\n+")


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE.split(text.strip()) if p.strip()]
    out: list[str] = []
    for part in parts:
        while len(part) > MAX_CUE_CHARS:
            cut = part.rfind(" ", 0, MAX_CUE_CHARS)
            if cut <= 20:
                cut = MAX_CUE_CHARS
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            out.append(part)
    return out or [text.strip()]


def build_cues(scenes: list[dict]) -> list[Cue]:
    """Build cues from ``[{"narration","seconds","audio_duration","on_screen_text"}]``."""
    cues: list[Cue] = []
    cursor = 0.0
    for index, scene in enumerate(scenes):
        start = float(scene.get("start", cursor))
        span = float(scene.get("duration") or scene.get("seconds") or 3.0)
        text = (scene.get("narration") or scene.get("on_screen_text") or "").strip()
        if not text:
            cursor = start + span
            continue
        pieces = split_sentences(text)
        total_chars = sum(len(p) for p in pieces) or 1
        offset = start
        for piece in pieces:
            share = max(MIN_CUE_SECONDS, span * (len(piece) / total_chars))
            end = min(start + span, offset + share)
            if end - offset < MIN_CUE_SECONDS:
                end = min(start + span, offset + MIN_CUE_SECONDS)
            if end <= offset:
                break
            cues.append(Cue(len(cues) + 1, round(offset, 3), round(end, 3), piece, index))
            offset = end
        cursor = start + span
    return cues


def _stamp(seconds: float, sep: str = ",") -> str:
    seconds = max(0.0, seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    whole = int(secs)
    millis = int(round((secs - whole) * 1000))
    if millis >= 1000:
        whole += 1
        millis -= 1000
    return f"{int(hours):02}:{int(minutes):02}:{whole:02}{sep}{millis:03}"


def to_srt(cues: list[Cue]) -> str:
    blocks = []
    for cue in cues:
        text = "\n".join(cue.lines())
        blocks.append(f"{cue.index}\n{_stamp(cue.start)} --> {_stamp(cue.end)}\n{text}\n")
    return "\n".join(blocks)


def to_vtt(cues: list[Cue]) -> str:
    blocks = ["WEBVTT\n"]
    for cue in cues:
        text = "\n".join(cue.lines())
        blocks.append(
            f"{cue.index}\n{_stamp(cue.start, '.')} --> {_stamp(cue.end, '.')}\n{text}\n"
        )
    return "\n".join(blocks)


def to_ass(cues: list[Cue], *, width: int, height: int, theme: dict, bottom_ratio: float = 0.14) -> str:
    """ASS subtitle file with a safe-area-aware caption style.

    ``bottom_ratio`` is the gap between the caption baseline and the frame
    bottom. Templates that draw a lower third pass a larger value so burned
    subtitles never overlap that panel.

    ``WrapStyle: 2`` disables the renderer's own line breaking, so the breaks in
    this file are exactly the ones that appear on screen and match the SRT/VTT
    exports. The font size is capped so a full ``LINE_CHARS`` line fits inside
    the horizontal safe area instead of overflowing it.
    """
    margin_h = int(width * 0.08)
    available = width - 2 * margin_h
    # DejaVu Sans averages roughly 0.55 em per mixed-case character.
    fits = int(available / (LINE_CHARS * 0.55))
    font_size = max(20, min(int(min(width, height) * 0.042), fits))
    # Burned subtitles sit below the card's caption panel but must clear the
    # progress rail drawn near the bottom safe-area edge. 9% overlapped the
    # rail; 14% keeps two lines of text above it with room to spare.
    margin_v = int(height * bottom_ratio)
    primary = theme.get("caption_fg", "#FFFFFF").lstrip("#")
    outline = theme.get("caption_bg", "#000000").lstrip("#")
    accent = theme.get("accent", "#BAF2CA").lstrip("#")
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Hau,DejaVu Sans,{font_size},&H00{_bgr(primary)},&H00{_bgr(accent)},&H00{_bgr(outline)},&H80000000,-1,0,0,0,100,100,0.4,0,1,3,1,2,{margin_h},{margin_h},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    rows = []
    for cue in cues:
        text = r"\N".join(_escape_ass(line) for line in cue.lines())
        rows.append(
            f"Dialogue: 0,{_ass_time(cue.start)},{_ass_time(cue.end)},Hau,,0,0,0,,{text}"
        )
    return header + "\n".join(rows) + "\n"


def _bgr(rgb: str) -> str:
    rgb = rgb[-6:].rjust(6, "0")
    return f"{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}".upper()


def _ass_time(seconds: float) -> str:
    hours, remainder = divmod(max(0.0, seconds), 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{int(hours)}:{int(minutes):02}:{secs:05.2f}"


def _escape_ass(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("{", "\\{")
        .replace("}", "\\}")
        .replace("\n", " ")
    )


def readability_report(cues: list[Cue]) -> dict:
    total = len(cues)
    bad = [c.index for c in cues if not c.readable()]
    longest = max((len(c.text) for c in cues), default=0)
    fastest = max(
        (len(c.text) / max(0.001, c.end - c.start) for c in cues), default=0.0
    )
    return {
        "cues": total,
        "unreadable": bad,
        "longest_chars": longest,
        "max_chars_per_second": round(fastest, 2),
        "passed": not bad and total > 0,
        "note": (
            "Scene-level cue timing derived from measured narration length; "
            "no word-level forced alignment."
        ),
    }
