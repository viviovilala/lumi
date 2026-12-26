"""Pydantic contracts for the request, storyboard and quality artefacts.

All models are strict (``extra="forbid"``). Model-generated content is always
parsed into these types before anything downstream consumes it, so a provider
can never smuggle commands, paths or unexpected fields into the pipeline.
"""
from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .config import (
    DEFAULT_MODEL,
    MAX_SCENE_SECONDS,
    MAX_SCENES,
    MIN_SCENE_SECONDS,
    MODEL_ALLOWLIST,
)

Aspect = Literal["9:16", "16:9", "1:1"]
Resolution = Literal["720p", "1080p"]
Language = Literal["id", "en"]
Mode = Literal["demo", "harouter"]
Theme = Literal["ink", "ocean", "ember", "sand", "graphite"]
Transition = Literal["cut", "crossfade", "fade", "slide", "wipe", "smoothleft", "circleopen"]
CaptionMode = Literal["card", "burn", "both", "none"]
VisualKind = Literal["card", "image", "video", "stock_image", "stock_video", "data"]
# Content templates. Each one changes scene geometry, motion and pacing rather
# than only the palette, so the output actually looks different.
Template = Literal[
    "explainer", "documentary", "faceless", "technews",
    "showcase", "dataviz", "cinematic",
]

# Characters that must never survive into model-supplied display text.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Source(_Strict):
    label: str = Field(min_length=1, max_length=200)
    url: str = Field(default="", max_length=500)
    note: str = Field(default="", max_length=240)

    @field_validator("url")
    @classmethod
    def _scheme(cls, value: str) -> str:
        if value and not re.match(r"^https?://", value):
            raise ValueError("source url must be http(s)")
        return value


class AssetRequirement(_Strict):
    kind: VisualKind = "card"
    description: str = Field(default="", max_length=240)
    asset_id: str | None = Field(default=None, max_length=64)
    keywords: list[str] = Field(default_factory=list, max_length=8)


class JobRequest(_Strict):
    topic: str = Field(min_length=3, max_length=500)
    language: Language = "id"
    mode: Mode = "demo"
    model: str = DEFAULT_MODEL
    aspect: Aspect = "9:16"
    resolution: Resolution = "720p"
    scenes: int = Field(default=3, ge=2, le=MAX_SCENES)
    voice: Literal["none", "espeak", "piper", "auto"] = "none"
    voice_id: str = Field(default="", max_length=80)
    theme: Theme = "ink"
    template: Template = "explainer"
    transition: Transition | None = None
    captions: CaptionMode | None = None
    tone: Literal["neutral", "energetic", "calm", "professional"] = "neutral"
    audience: str = Field(default="", max_length=200)
    objective: str = Field(default="", max_length=300)
    # Reference to a previously approved storyboard version. When set the
    # planner stage is skipped and the stored storyboard is rendered as-is.
    storyboard_id: str | None = Field(default=None, max_length=64)
    storyboard_version: int | None = Field(default=None, ge=1)
    asset_ids: list[str] = Field(default_factory=list, max_length=24)
    sources: list[Source] = Field(default_factory=list, max_length=6)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)

    @field_validator("topic", "audience", "objective")
    @classmethod
    def _clean(cls, value: str) -> str:
        return _CONTROL.sub("", value)

    @field_validator("asset_ids")
    @classmethod
    def _asset_ids(cls, value: list[str]) -> list[str]:
        from uuid import UUID

        out = []
        for item in value:
            try:
                out.append(str(UUID(str(item))))
            except (ValueError, AttributeError, TypeError):
                raise ValueError("asset_ids must contain UUIDs") from None
        if len(set(out)) != len(out):
            raise ValueError("asset_ids must be unique")
        return out


class DataPoint(_Strict):
    """One labelled value rendered as a bar by the data-visualisation template."""

    label: str = Field(min_length=1, max_length=32)
    value: float = Field(ge=0, le=1_000_000_000)

    @field_validator("label")
    @classmethod
    def _clean_label(cls, value: str) -> str:
        return _CONTROL.sub("", value)


class Scene(_Strict):
    heading: str = Field(min_length=1, max_length=70)
    body: str = Field(min_length=1, max_length=145)
    narration: str = Field(min_length=1, max_length=220)
    seconds: int = Field(ge=MIN_SCENE_SECONDS, le=MAX_SCENE_SECONDS)
    visual: str = Field(default="", max_length=240)
    camera: str = Field(default="", max_length=120)
    on_screen_text: str = Field(default="", max_length=120)
    transition: Transition | None = None
    asset: AssetRequirement | None = None
    sources: list[Source] = Field(default_factory=list, max_length=4)
    # Optional data points for the data-visualisation template. Values are
    # validated as plain numbers; labels are display text only.
    data: list[DataPoint] = Field(default_factory=list, max_length=8)

    @field_validator("heading", "body", "narration", "visual", "camera", "on_screen_text")
    @classmethod
    def _clean(cls, value: str) -> str:
        return _CONTROL.sub("", value)


class Plan(_Strict):
    """Legacy 2-field storyboard shape kept for backwards compatibility."""

    title: str = Field(min_length=1, max_length=100)
    scenes: list[Scene] = Field(min_length=2, max_length=MAX_SCENES)


class StoryboardMeta(_Strict):
    title: str = Field(min_length=1, max_length=100)
    objective: str = Field(default="", max_length=300)
    audience: str = Field(default="", max_length=200)
    hook: str = Field(default="", max_length=220)
    tone: str = Field(default="neutral", max_length=40)
    language: Language = "id"


class Storyboard(_Strict):
    meta: StoryboardMeta
    scenes: list[Scene] = Field(min_length=2, max_length=MAX_SCENES)
    sources: list[Source] = Field(default_factory=list, max_length=12)
    generator: str = Field(default="demo", max_length=120)
    model: str = Field(default="", max_length=120)

    @property
    def title(self) -> str:
        return self.meta.title

    def total_seconds(self) -> float:
        return float(sum(scene.seconds for scene in self.scenes))


class StoryboardVersion(_Strict):
    """A persisted, immutable snapshot of an editable storyboard."""

    storyboard_id: str
    version: int = Field(ge=1)
    status: Literal["draft", "approved", "superseded"] = "draft"
    created: float
    approved_at: float | None = None
    approved_by: str = Field(default="", max_length=80)
    storyboard: Storyboard


class JobStatus(_Strict):
    id: str
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    stage: str
    progress: int = Field(ge=0, le=100)
    error: str | None = None
    error_code: str | None = None
    attempt: int = 0
    created: float
    updated: float
    request: JobRequest


class QCReport(_Strict):
    width: int
    height: int
    duration: float
    video_codec: str
    audio_codec: str | None = None
    fps: float = 24.0
    voice: str = "none"
    voice_engine: str | None = None
    scene_count: int
    aspect: str = "9:16"
    resolution: str = "720p"
    bitrate: int | None = None
    file_bytes: int | None = None
    audio_duration: float | None = None
    av_drift_seconds: float | None = None
    subtitle_cues: int = 0
    black_frame_ratio: float | None = None
    loudness_lufs: float | None = None
    checks: dict[str, bool] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    passed: bool = True


def parse_structured(content: str) -> dict:
    """Extract the first JSON object from an LLM response.

    Handles bare JSON, fenced blocks, and leading prose by scanning for a
    balanced object. Never evaluates code.
    """
    if not isinstance(content, str):
        raise ValueError("Model response was not text")
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escape = False
        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(text[start : index + 1])
                        if isinstance(parsed, dict):
                            return parsed
                    except json.JSONDecodeError:
                        pass
                    break
        start = text.find("{", start + 1)
    raise ValueError("No JSON object found in model response")


def validate_request(req: JobRequest) -> None:
    """Cross-field validation that pydantic cannot express cleanly."""
    if req.model not in MODEL_ALLOWLIST:
        raise ValueError("Model is not in the configured allowlist")
    if req.mode == "harouter" and not req.model:
        raise ValueError("Model is required for live generation")
    if req.storyboard_version is not None and not req.storyboard_id:
        raise ValueError("storyboard_version requires storyboard_id")


class StoryboardApproval(_Strict):
    """Body for the approval endpoint."""

    approved: bool = True
    note: str = Field(default="", max_length=300)
    approved_by: str = Field(default="operator", max_length=80)


class ScenePatch(_Strict):
    """Partial scene update. All fields optional; unset fields are preserved."""

    heading: str | None = Field(default=None, min_length=1, max_length=70)
    body: str | None = Field(default=None, min_length=1, max_length=145)
    narration: str | None = Field(default=None, min_length=1, max_length=220)
    seconds: int | None = Field(default=None, ge=MIN_SCENE_SECONDS, le=MAX_SCENE_SECONDS)
    visual: str | None = Field(default=None, max_length=240)
    camera: str | None = Field(default=None, max_length=120)
    on_screen_text: str | None = Field(default=None, max_length=120)
    transition: Transition | None = None
    asset: AssetRequirement | None = None

    @model_validator(mode="after")
    def _at_least_one(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        return self


class SceneRegenerateRequest(_Strict):
    """Ask the provider to rewrite a single scene."""

    instruction: str = Field(default="", max_length=300)
    keep_heading: bool = True


class StoryboardGenerateRequest(_Strict):
    topic: str = Field(min_length=3, max_length=500)
    language: Language = "id"
    scenes: int = Field(default=3, ge=2, le=MAX_SCENES)
    mode: Mode = "demo"
    model: str = DEFAULT_MODEL
    tone: Literal["neutral", "energetic", "calm", "professional"] = "neutral"
    audience: str = Field(default="", max_length=200)
    objective: str = Field(default="", max_length=300)
    aspect: Aspect = "9:16"
    sources: list[Source] = Field(default_factory=list, max_length=6)
    template: Template = "explainer"


class VoicePreviewRequest(_Strict):
    """Synthesise a short spoken sample so an operator can judge a voice."""

    text: str = Field(default="", max_length=220)
    language: Language = "id"
    engine: str = Field(default="", max_length=20)
    voice_id: str = Field(default="", max_length=80)
    rate: int | None = Field(default=None, ge=80, le=400)


class NativeVideoRequest(_Strict):
    """Submit a job to an optional native video provider.

    Nothing here is wired to a real provider yet. The adapter is registered as
    unavailable and the API returns 409, so a caller cannot mistake this for a
    working text-to-video feature.
    """

    prompt: str = Field(min_length=8, max_length=1200)
    provider: Literal["comfyui", "wan", "ltx", "auto"] = "auto"
    seconds: int = Field(default=5, ge=2, le=30)
    aspect: Aspect = "9:16"
    negative_prompt: str = Field(default="", max_length=600)
