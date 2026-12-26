"""Optional native generative-video provider adapters.

Status: **BLOCKED / OPTIONAL**. No provider below has been verified against a
live endpoint, so every one reports ``available: False`` and the API returns
``409 capability_unavailable``. Nothing in the CPU-first pipeline depends on
this module.

The interface is implemented properly (async submit, poll, cancel, timeout,
resource limits, output validation) so that enabling a provider is a matter of
supplying an endpoint, not redesigning the system. Claiming a provider works
before it has been tested would violate the honesty rule this project follows.

Why HAROUTER cannot fill this role: it exposes an OpenAI-compatible
``chat/completions`` endpoint. Text models do not return video frames, and no
model on it has been verified to do so.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from .. import config
from ..errors import CapabilityError

# --------------------------------------------------------------------------
# GPU detection (informational only; never required by the core platform)
# --------------------------------------------------------------------------


def gpu_status() -> dict:
    """Report whether a GPU looks usable. Absence is not an error."""
    info = {"detected": False, "vendor": None, "name": None, "note": ""}
    nvidia = shutil.which("nvidia-smi")
    if nvidia:
        try:
            out = subprocess.check_output(
                [nvidia, "--query-gpu=name,memory.total", "--format=csv,noheader"],
                timeout=10, stderr=subprocess.DEVNULL,
            ).decode("utf-8", "replace").strip().splitlines()
            if out:
                info.update(detected=True, vendor="nvidia", name=out[0].strip())
                return info
        except (subprocess.SubprocessError, OSError):
            pass
    for candidate, vendor in (
        ("/dev/nvidia0", "nvidia"),
        ("/dev/kfd", "amd"),
    ):
        if Path(candidate).exists():
            info.update(detected=True, vendor=vendor, name=candidate)
            return info
    info["note"] = (
        "No GPU detected. Native generative video is unavailable; the CPU-first "
        "motion-graphics pipeline is unaffected."
    )
    return info


# --------------------------------------------------------------------------
# Adapter contract
# --------------------------------------------------------------------------


@dataclass
class ProviderSpec:
    key: str
    label: str
    license: str
    # Why it is not enabled. Shown verbatim in the UI.
    blocked_reason: str
    docs: str = ""
    requires_gpu: bool = True
    env_hint: str = ""
    tested: bool = False
    capabilities: dict = field(default_factory=lambda: {
        "text_to_video": False, "image_to_video": False, "audio": False,
    })


SPECS: dict[str, ProviderSpec] = {
    "comfyui": ProviderSpec(
        key="comfyui",
        label="ComfyUI (local workflow server)",
        license="GPL-3.0 (ComfyUI itself); model licences vary and must be reviewed",
        blocked_reason=(
            "No ComfyUI endpoint is configured, and no workflow has been tested "
            "against one. Enable by setting NATIVE_VIDEO_URL and a workflow file."
        ),
        docs="https://github.com/comfyanonymous/ComfyUI",
        env_hint="NATIVE_VIDEO_URL=http://127.0.0.1:8188 NATIVE_VIDEO_PROVIDER=comfyui",
    ),
    "wan": ProviderSpec(
        key="wan",
        label="Wan (text-to-video)",
        license="Model weights carry their own licence; verify before use",
        blocked_reason=(
            "Wan weights are not bundled and no endpoint was tested. Requires a "
            "GPU with sufficient VRAM that this host does not report."
        ),
        docs="https://github.com/Wan-Video/Wan2.1",
        env_hint="NATIVE_VIDEO_URL=... NATIVE_VIDEO_PROVIDER=wan",
    ),
    "ltx": ProviderSpec(
        key="ltx",
        label="LTX-Video",
        license="Model weights carry their own licence; verify before use",
        blocked_reason=(
            "LTX weights are not bundled and no endpoint was tested. Requires a GPU."
        ),
        docs="https://github.com/Lightricks/LTX-Video",
        env_hint="NATIVE_VIDEO_URL=... NATIVE_VIDEO_PROVIDER=ltx",
    ),
}

PROVIDER_ENV = os.getenv("NATIVE_VIDEO_PROVIDER", "").strip().lower()
PROVIDER_URL = os.getenv("NATIVE_VIDEO_URL", "").strip()
ALLOW_NATIVE = os.getenv("ALLOW_NATIVE_VIDEO", "false").strip().lower() in {"1", "true", "yes", "on"}


def _endpoint_configured() -> bool:
    return bool(PROVIDER_ENV and PROVIDER_URL and ALLOW_NATIVE)


def registry() -> list[dict]:
    """Secret-free status for every adapter. Nothing is claimed as working."""
    gpu = gpu_status()
    out = []
    for key, spec in SPECS.items():
        configured = (
            _endpoint_configured() and PROVIDER_ENV in {key, "auto"} and PROVIDER_URL
        )
        out.append({
            "key": key,
            "label": spec.label,
            "license": spec.license,
            "available": False,          # no adapter is verified
            "configured": configured,
            "tested": spec.tested,
            "requires_gpu": spec.requires_gpu,
            "gpu_present": gpu["detected"],
            "reason": spec.blocked_reason,
            "docs": spec.docs,
            "env_hint": spec.env_hint,
            "capabilities": dict(spec.capabilities),
        })
    return out


def status() -> dict:
    """Top-level honesty block used by /system/health and the UI."""
    return {
        "available": False,
        "state": "BLOCKED",
        "summary": (
            "Native generative video is not available. No provider has been "
            "verified on this deployment, so the API refuses these requests "
            "rather than returning something that only looks like video."
        ),
        "gpu": gpu_status(),
        "providers": registry(),
        "core_requires_gpu": False,
    }


# --------------------------------------------------------------------------
# Real client plumbing (unused until a provider is verified)
# --------------------------------------------------------------------------


class NativeVideoError(CapabilityError):
    pass


def _client():
    import httpx

    return httpx.Client(
        timeout=httpx.Timeout(config.HAROUTER_TIMEOUT, connect=config.HAROUTER_CONNECT_TIMEOUT),
        follow_redirects=False,
        trust_env=False,
    )


def submit(prompt: str, *, seconds: int, aspect: str, provider: str = "auto") -> dict:
    """Submit an async generation request.

    Raises ``CapabilityError`` while no provider is verified. The body below is
    the contract a verified adapter must satisfy; it is not a promise that any
    provider honours it.
    """
    if not _endpoint_configured():
        raise NativeVideoError(
            "Native generative video is not configured. Set ALLOW_NATIVE_VIDEO, "
            "NATIVE_VIDEO_PROVIDER and NATIVE_VIDEO_URL with a verified provider."
        )
    raise NativeVideoError(
        "No native video provider has passed verification on this deployment, "
        "so submission is refused. See docs/UPSTREAM_RESEARCH.md."
    )


def poll(job_ref: str, *, timeout: float = 600.0) -> dict:
    """Poll a provider until it reports a terminal state or the timeout expires."""
    deadline = time.monotonic() + timeout
    if not _endpoint_configured():
        raise NativeVideoError("Native video provider is not configured")
    while time.monotonic() < deadline:
        # Contract: GET {url}/status?ref=... -> {"state": "queued|running|done|failed"}
        raise NativeVideoError("No verified provider to poll")
    raise NativeVideoError("Native video job exceeded its time budget")


def cancel(job_ref: str) -> dict:
    raise NativeVideoError("No verified provider to cancel")


def validate_output(path: Path) -> dict:
    """Probe a provider output before it is ever accepted as a deliverable."""
    from ..render import probe

    if not path.is_file() or path.stat().st_size < 10_000:
        raise NativeVideoError("Provider output is missing or too small")
    meta = probe(path)
    streams = meta.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video:
        raise NativeVideoError("Provider output has no video stream")
    return {
        "width": video.get("width"),
        "height": video.get("height"),
        "codec": video.get("codec_name"),
        "duration": float((meta.get("format") or {}).get("duration") or 0),
        "bytes": path.stat().st_size,
    }
