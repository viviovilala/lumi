"""Pipeline stage registry.

Each stage declares its own progress band, timeout and retry policy so a worker
can report precise progress and the UI can explain where a job is.
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import config


@dataclass(frozen=True)
class Stage:
    key: str
    label: str
    start: int
    end: int
    timeout: int
    max_attempts: int = 1
    retryable: bool = False

    @property
    def progress(self) -> int:
        return self.start


STAGES: tuple[Stage, ...] = (
    Stage("validate", "Validating request", 2, 6, 30),
    Stage("storyboard", "Generating storyboard", 6, 22, config.HAROUTER_TIMEOUT * 3 + 60, 2, True),
    Stage("assets", "Preparing assets", 22, 30, 120, 1, False),
    Stage("voice", "Synthesising narration", 30, 48, 900, 2, True),
    Stage("subtitles", "Timing subtitles", 48, 54, 60, 1, False),
    Stage("compose", "Composing timeline", 54, 62, 180, 1, False),
    Stage("render", "Rendering video", 62, 88, config.FFMPEG_TIMEOUT * 3, 1, True),
    Stage("qc", "Quality control", 88, 95, 300, 1, False),
    Stage("finalize", "Finalising output", 95, 99, 60, 1, False),
    Stage("complete", "Complete", 100, 100, 10),
)

BY_KEY = {stage.key: stage for stage in STAGES}


def stage(key: str) -> Stage:
    return BY_KEY[key]


def progress_between(key: str, fraction: float) -> int:
    item = BY_KEY[key]
    fraction = max(0.0, min(1.0, fraction))
    return int(item.start + (item.end - item.start) * fraction)


def describe() -> list[dict]:
    return [
        {
            "key": s.key,
            "label": s.label,
            "progress": [s.start, s.end],
            "timeout_seconds": s.timeout,
            "max_attempts": s.max_attempts,
            "retryable": s.retryable,
        }
        for s in STAGES
    ]
