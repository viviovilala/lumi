"""Speech synthesis providers with an explicit capability report.

Every provider is probed at runtime. Nothing is assumed to be installed: the
health endpoint reports exactly which engines are usable on the current host,
and the renderer refuses to promise audio it cannot produce.

Engines
-------
``espeak``  espeak-ng CLI (GPL-3.0+, robotic but fully offline and free)
``piper``   piper CLI with a local ONNX voice model (MIT runtime, model licences vary)
``sapi``    Windows SAPI via PowerShell System.Speech (Windows hosts only)
``say``     macOS ``say`` (macOS hosts only)

There is deliberately no cloud TTS provider: no key, no terms review, no cost
control would exist, so adding one would violate the no-undeclared-provider rule.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

from .. import config
from ..errors import CapabilityError


def _which(name: str) -> str | None:
    return shutil.which(name)


def probe_duration(path: Path) -> float:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
            timeout=20,
            stderr=subprocess.DEVNULL,
        )
        return round(float(json.loads(out)["format"]["duration"]), 3)
    except (subprocess.SubprocessError, ValueError, KeyError, OSError):
        return 0.0


def normalize_audio(source: Path, target: Path, *, sample_rate: int = 48000) -> Path:
    """Loudness-normalise and resample narration so every scene mixes equally.

    FFmpeg's ``loudnorm`` measures integrated loudness over its whole input. On a
    very short clip (a two-second sentence) the measurement is dominated by the
    gate's start-up behaviour and it can attenuate by tens of dB instead of
    lifting the level — measured here as a -21 dBFS clip becoming -53 dBFS.

    Padding with silence first gives the filter a statistically usable window,
    after which it behaves correctly (-19 dBFS for the same clip). The padding
    is removed again by trimming to the original duration, so scene timing does
    not change.
    """
    original = probe_duration(source)
    # ~3 s of headroom for the loudness measurement window, then trim back to
    # the original length so scene timing is unchanged.
    filters = "apad=pad_dur=3,loudnorm=I=-16:TP=-1.5:LRA=11"
    if original > 0:
        filters += f",atrim=0:{original:.3f}"
    filters += f",aresample={sample_rate},aformat=sample_fmts=s16:channel_layouts=mono"
    try:
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(source), "-af", filters,
                "-ar", str(sample_rate), "-ac", "1", str(target),
            ],
            check=True,
            timeout=180,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return target
    except (subprocess.SubprocessError, OSError):
        raise CapabilityError("Audio normalisation failed") from None


def write_silence(target: Path, seconds: float, *, sample_rate: int = 48000) -> Path:
    """Deterministic silent track used by the demo when no voice is requested."""
    frames = max(1, int(round(seconds * sample_rate)))
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(b"\x00\x00" * frames)
    return target


@dataclass
class Voice:
    id: str
    language: str
    label: str


class TTSProvider:
    name = "base"
    license = "unknown"

    def available(self) -> bool:
        raise NotImplementedError

    def voices(self) -> list[Voice]:
        return []

    def synthesize(self, text: str, *, language: str, voice_id: str, out: Path) -> Path:
        raise NotImplementedError

    def describe(self) -> dict:
        return {
            "name": self.name,
            "available": self.available(),
            "license": self.license,
            "voices": [v.__dict__ for v in self.voices()],
            "note": self.note(),
        }

    def note(self) -> str:
        return ""


class EspeakProvider(TTSProvider):
    name = "espeak"
    license = "GPL-3.0-or-later (espeak-ng)"

    def available(self) -> bool:
        return _which("espeak-ng") is not None

    def voices(self) -> list[Voice]:
        return [
            Voice("id", "id", "Indonesian (espeak-ng)"),
            Voice("en", "en", "English (espeak-ng)"),
        ]

    def note(self) -> str:
        return "Robotic formant synthesis; suitable for draft review, not final broadcast."

    def synthesize(self, text: str, *, language: str, voice_id: str, out: Path) -> Path:
        voice = voice_id or ("id" if language == "id" else "en")
        subprocess.run(
            [
                "espeak-ng", "-v", voice, "-s", str(config.TTS_RATE),
                "-w", str(out), "--", text,
            ],
            check=True,
            timeout=120,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return out


class PiperProvider(TTSProvider):
    name = "piper"
    license = "MIT runtime; individual voice models carry their own licence"

    def available(self) -> bool:
        return _which(config.PIPER_BIN) is not None and bool(
            config.PIPER_MODEL_ID or config.PIPER_MODEL_EN
        )

    def voices(self) -> list[Voice]:
        out = []
        if config.PIPER_MODEL_ID:
            out.append(Voice("id", "id", "Indonesian (piper local model)"))
        if config.PIPER_MODEL_EN:
            out.append(Voice("en", "en", "English (piper local model)"))
        return out

    def note(self) -> str:
        return (
            "Requires an operator-supplied ONNX voice model. Model licences are not "
            "covered by this project and must be reviewed before distribution."
        )

    def synthesize(self, text: str, *, language: str, voice_id: str, out: Path) -> Path:
        model = config.PIPER_MODEL_ID if language == "id" else config.PIPER_MODEL_EN
        if not model:
            raise CapabilityError("No piper voice model configured for this language")
        subprocess.run(
            [config.PIPER_BIN, "--model", model, "--output_file", str(out)],
            input=text.encode("utf-8"),
            check=True,
            timeout=180,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return out


class SapiProvider(TTSProvider):
    name = "sapi"
    license = "Windows System.Speech (host OS component)"

    def available(self) -> bool:
        return sys.platform == "win32" and _which("powershell") is not None

    def voices(self) -> list[Voice]:
        return [Voice("default", "id", "Windows default voice (host dependent)"),
                Voice("default", "en", "Windows default voice (host dependent)")]

    def note(self) -> str:
        return "Only available on Windows hosts; voice quality and language support vary."

    def synthesize(self, text: str, *, language: str, voice_id: str, out: Path) -> Path:
        # Text is passed through a here-string literal, never string-interpolated
        # into PowerShell code.
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            f"$t=Get-Content -Raw -LiteralPath '{out}.txt';"
            f"$s.SetOutputToWaveFile('{out}');$s.Speak($t);$s.Dispose()"
        )
        text_file = Path(str(out) + ".txt")
        text_file.write_text(text, encoding="utf-8")
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                check=True,
                timeout=180,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        finally:
            text_file.unlink(missing_ok=True)
        return out


class SayProvider(TTSProvider):
    name = "say"
    license = "macOS say (host OS component)"

    def available(self) -> bool:
        return sys.platform == "darwin" and _which("say") is not None

    def voices(self) -> list[Voice]:
        return [Voice("default", "en", "macOS default voice")]

    def note(self) -> str:
        return "macOS only."

    def synthesize(self, text: str, *, language: str, voice_id: str, out: Path) -> Path:
        subprocess.run(
            ["say", "-o", str(out), "--data-format=LEF32@22050", text],
            check=True,
            timeout=180,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return out


PROVIDERS: list[TTSProvider] = [
    PiperProvider(),
    EspeakProvider(),
    SapiProvider(),
    SayProvider(),
]


def available_engines() -> list[dict]:
    return [p.describe() for p in PROVIDERS]


def select(preference: str | None = None) -> TTSProvider:
    """Resolve the configured engine, falling back only within known providers.

    An explicitly requested engine that does not exist is an error rather than a
    silent fallback: an operator who asks for "piper" must not unknowingly get
    the robotic espeak voice.
    """
    preference = (preference or config.TTS_ENGINE or "auto").lower()
    if preference in {"none", "off"}:
        raise CapabilityError("Voice synthesis is disabled by configuration")
    ordered = PROVIDERS
    if preference != "auto":
        known = {p.name for p in PROVIDERS}
        if preference not in known:
            raise CapabilityError(
                f"Unknown voice engine '{preference}'. Available: {', '.join(sorted(known))}"
            )
        ordered = [p for p in PROVIDERS if p.name == preference] + [
            p for p in PROVIDERS if p.name != preference
        ]
        strict = [p for p in PROVIDERS if p.name == preference]
        if strict and not strict[0].available():
            raise CapabilityError(
                f"Requested voice engine '{preference}' is not available on this host"
            )
    for provider in ordered:
        if provider.available():
            return provider
    raise CapabilityError(
        "No speech engine is installed on this host; install espeak-ng or set TTS_ENGINE=none"
    )


def synthesize_scene(
    text: str,
    *,
    language: str,
    workdir: Path,
    voice_id: str = "",
    engine: str | None = None,
) -> dict:
    """Render one scene's narration to a normalised WAV and measure it."""
    if not text.strip():
        raise CapabilityError("Narration is empty")
    if len(text) > config.TTS_MAX_CHARS:
        raise CapabilityError("Narration exceeds the configured character limit")
    provider = select(engine)
    workdir.mkdir(parents=True, exist_ok=True)
    raw = workdir / "narration-raw.wav"
    provider.synthesize(text, language=language, voice_id=voice_id, out=raw)
    if not raw.is_file() or raw.stat().st_size == 0:
        raise CapabilityError("Speech engine produced no audio")
    normalised = normalize_audio(raw, workdir / "narration.wav")
    duration = probe_duration(normalised)
    if duration <= 0.05:
        raise CapabilityError("Speech engine produced unreadable audio")
    raw.unlink(missing_ok=True)
    return {
        "path": normalised,
        "duration": duration,
        "engine": provider.name,
        "voice_id": voice_id or ("id" if language == "id" else "en"),
        "language": language,
        "chars": len(text),
    }


def engine_report() -> dict:
    """Secret-free status block for the system health screen."""
    engines = available_engines()
    usable = [e for e in engines if e["available"]]
    return {
        "configured": config.TTS_ENGINE,
        "usable": [e["name"] for e in usable],
        "engines": engines,
        "natural_speech": next(
            (e["name"] for e in usable if e["name"] == "piper"), None
        ),
        "limitation": (
            None
            if any(e["name"] == "piper" for e in usable)
            else "No neural voice engine configured; available engines are robotic."
        ),
    }


def estimate_duration(text: str, language: str = "id") -> float:
    """Rough fallback duration used only for planning, never for QC."""
    words = max(1, len(text.split()))
    wpm = 145 if language == "id" else 160
    return round(words / wpm * 60.0, 2)
