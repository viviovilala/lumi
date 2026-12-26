"""Content templates.

A template is not a colour preset. It changes scene geometry, motion, pacing and
which elements are drawn, so an explainer and a cinematic piece from the same
storyboard do not look alike.

Every template here renders real MP4 output through the normal pipeline. None of
them is a preview stub.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Motion vocabulary. ``ken_burns`` drives the still-image push/pull, ``reveal``
# drives how the type enters, ``accent`` drives the decorative element.
MOTIONS = {"ken_burns", "wipe", "rise", "track", "pulse", "slide", "zoom"}


@dataclass(frozen=True)
class Template:
    key: str
    label: str
    description: str
    # Layout geometry
    title_scale: float = 0.072     # heading size as a fraction of the short side
    body_scale: float = 0.039
    body_opacity: int = 255
    show_progress: bool = True
    show_kicker: bool = True
    # Motion
    ken_burns: bool = True
    ken_burns_zoom: float = 1.09
    reveal: str = "rise"           # rise | wipe | fade | none
    reveal_frames: int = 12
    # Framing
    letterbox: bool = False
    vignette: float = 0.0
    grain: float = 0.0
    # Accent
    accent_bar: bool = True
    lower_third: bool = False
    intro_card: bool = False
    outro_card: bool = False
    # Scene requirements
    requires_data: bool = False
    default_transition: str = "crossfade"
    default_theme: str = "ink"
    default_aspect: str = "9:16"
    # Honest note shown in the UI and in the QC report.
    note: str = ""


TEMPLATES: dict[str, Template] = {
    "explainer": Template(
        key="explainer",
        label="Educational explainer",
        description="Calm cards, clear hierarchy, progress rail, soft crossfades.",
        title_scale=0.072, body_scale=0.039,
        ken_burns_zoom=1.07, reveal="rise", reveal_frames=12,
        default_transition="crossfade", default_theme="ocean", default_aspect="9:16",
        note="Built for teaching a single idea per scene.",
    ),
    "documentary": Template(
        key="documentary",
        label="Documentary storytelling",
        description="Letterboxed, low-key grade, slow drift, lower-third captions.",
        title_scale=0.064, body_scale=0.034, body_opacity=230,
        letterbox=True, vignette=0.55, grain=0.18,
        ken_burns_zoom=1.05, reveal="fade", reveal_frames=20,
        lower_third=True, accent_bar=False,
        default_transition="fade", default_theme="graphite", default_aspect="16:9",
        note="Suited to narration over licensed stills or footage.",
    ),
    "faceless": Template(
        key="faceless",
        label="Faceless short video",
        description="Bold vertical type, fast cuts, high contrast, big captions.",
        title_scale=0.096, body_scale=0.044,
        ken_burns_zoom=1.12, reveal="wipe", reveal_frames=8,
        show_progress=False, accent_bar=True,
        default_transition="cut", default_theme="ember", default_aspect="9:16",
        note="Pacing optimised for 9:16 social feeds.",
    ),
    "technews": Template(
        key="technews",
        label="Technology news",
        description="Kicker bar, timestamp, crisp sans type, quick wipes.",
        title_scale=0.076, body_scale=0.036,
        ken_burns_zoom=1.08, reveal="slide", reveal_frames=10,
        default_transition="smoothleft", default_theme="ink", default_aspect="9:16",
        note="Ticker-style framing for short news items.",
    ),
    "showcase": Template(
        key="showcase",
        label="Product showcase",
        description="Centred hero, generous margins, gentle zoom, accent underline.",
        title_scale=0.080, body_scale=0.038,
        ken_burns_zoom=1.10, reveal="zoom", reveal_frames=14,
        lower_third=True,
        default_transition="crossfade", default_theme="sand", default_aspect="9:16",
        note="Designed around a single uploaded product still or clip.",
    ),
    "dataviz": Template(
        key="dataviz",
        label="Data visualisation",
        description="Animated horizontal bars with value labels from scene data.",
        title_scale=0.068, body_scale=0.034,
        ken_burns=False, reveal="wipe", reveal_frames=10,
        accent_bar=True, requires_data=True,
        default_transition="fade", default_theme="ocean", default_aspect="16:9",
        note="Bars animate from zero; values come from the storyboard data field.",
    ),
    "cinematic": Template(
        key="cinematic",
        label="Cinematic presentation",
        description="2.39:1 letterbox inside the frame, slow push, film grain, title cards.",
        title_scale=0.070, body_scale=0.032, body_opacity=210,
        letterbox=True, vignette=0.70, grain=0.26,
        ken_burns_zoom=1.06, reveal="fade", reveal_frames=24,
        intro_card=True, outro_card=True, show_progress=False,
        accent_bar=False,
        default_transition="fade", default_theme="graphite", default_aspect="16:9",
        note="Opening and closing cards are generated, not stock footage.",
    ),
}

DEFAULT_TEMPLATE = "explainer"


def get(name: str | None) -> Template:
    return TEMPLATES.get((name or "").strip().lower(), TEMPLATES[DEFAULT_TEMPLATE])


def registry() -> list[dict]:
    """Public list for the API and UI. No behaviour is hidden from the operator."""
    return [
        {
            "key": t.key,
            "label": t.label,
            "description": t.description,
            "default_transition": t.default_transition,
            "default_theme": t.default_theme,
            "default_aspect": t.default_aspect,
            "requires_data": t.requires_data,
            "letterbox": t.letterbox,
            "intro_card": t.intro_card,
            "outro_card": t.outro_card,
            "note": t.note,
        }
        for t in TEMPLATES.values()
    ]
