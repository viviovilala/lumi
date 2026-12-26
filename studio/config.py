"""Central configuration. Every value is operator-controlled through the environment.

Secrets are read from the environment only. Nothing here is written to disk,
returned by the API or included in logs.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _int(name, default, minimum=None, maximum=None):
    try:
        value = int(os.getenv(name, "").strip() or default)
    except ValueError:
        value = int(default)
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _bool(name, default=False):
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _float(name, default, minimum=None):
    try:
        value = float(os.getenv(name, "").strip() or default)
    except ValueError:
        value = float(default)
    return max(minimum, value) if minimum is not None else value


def _csv(name, default=""):
    raw = os.getenv(name, default)
    return tuple(item.strip() for item in raw.split(",") if item.strip())


# --------------------------------------------------------------------------
# Identity / storage
# --------------------------------------------------------------------------
DATA = Path(os.getenv("STUDIO_DATA", "./data")).resolve()
API_TOKEN = os.getenv("STUDIO_API_TOKEN", "")
# Optional read-only token. Empty means read-only access is disabled.
READ_TOKEN = os.getenv("STUDIO_READ_TOKEN", "")
ALLOW_UNAUTHENTICATED_LOCAL = _bool("STUDIO_ALLOW_UNAUTH_LOCAL", False)

ARTIFACT_ROOT = DATA / "artifacts"
UPLOAD_ROOT = DATA / "assets"
DB_FILE = DATA / "jobs.sqlite3"

# --------------------------------------------------------------------------
# HAROUTER (OpenAI-compatible chat provider)
# --------------------------------------------------------------------------
HAROUTER_URL = os.getenv("HAROUTER_BASE_URL", "https://api.harouter.my.id/v1").rstrip("/")
HAROUTER_KEY = os.getenv("HAROUTER_API_KEY", "")
DEFAULT_MODEL = os.getenv("HAROUTER_MODEL", "deepseek-v4.1-flash-1214")
MODELS = tuple(dict.fromkeys([
    DEFAULT_MODEL,
    "deepseek-v4.1-flash-1214",
    "deepseek-v4.1-flash-1017",
    "glm-5.3",
    "nemotron-3.5-super-vl",
    "sensenova-6.9-flash",
    "Mercury-3",
    "solar-mini-4.5",
    "subq-savant-1.5",
]))
# Operator may shrink or extend the allowlist without touching code.
MODEL_ALLOWLIST = tuple(dict.fromkeys(_csv("HAROUTER_ALLOWED_MODELS") or MODELS))

HAROUTER_TIMEOUT = _float("HAROUTER_TIMEOUT_SECONDS", 90.0, minimum=5.0)
HAROUTER_CONNECT_TIMEOUT = _float("HAROUTER_CONNECT_TIMEOUT", 15.0, minimum=3.0)
HAROUTER_MAX_RETRIES = _int("HAROUTER_MAX_RETRIES", 2, 0, 5)
HAROUTER_BACKOFF = _float("HAROUTER_RETRY_BACKOFF", 1.5, minimum=0.2)
HAROUTER_MAX_TOKENS = _int("HAROUTER_MAX_TOKENS", 1600, 256, 8192)
HAROUTER_TEMPERATURE = _float("HAROUTER_TEMPERATURE", 0.4, minimum=0.0)
# Hard cap so a runaway provider call cannot consume unbounded budget.
HAROUTER_DAILY_CALL_BUDGET = _int("HAROUTER_DAILY_CALL_BUDGET", 200, 0)

# --------------------------------------------------------------------------
# Queue / worker
# --------------------------------------------------------------------------
MAX_JOBS = _int("MAX_PENDING_JOBS", 15, 1, 200)
LEASE_SECONDS = _int("JOB_LEASE_SECONDS", 900, 60, 7200)
STAGE_TIMEOUT = _int("STAGE_TIMEOUT_SECONDS", 600, 30, 7200)
JOB_TIMEOUT = _int("JOB_TIMEOUT_SECONDS", 3600, 60, 21600)
WORKER_POLL_SECONDS = _float("WORKER_POLL_SECONDS", 2.0, minimum=0.2)
WORKER_HEARTBEAT_SECONDS = _float("WORKER_HEARTBEAT_SECONDS", 10.0, minimum=1.0)
WORKER_STALE_SECONDS = _int("WORKER_STALE_SECONDS", 60, 15, 3600)
STAGE_MAX_ATTEMPTS = _int("STAGE_MAX_ATTEMPTS", 2, 1, 4)

# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------
FFMPEG_THREADS = _int("FFMPEG_THREADS", 2, 1, 64)
FFMPEG_PRESET = os.getenv("FFMPEG_PRESET", "veryfast")
FFMPEG_CRF = _int("FFMPEG_CRF", 22, 0, 51)
FFMPEG_TIMEOUT = _int("FFMPEG_TIMEOUT_SECONDS", 600, 30, 7200)
RENDER_FPS = _int("RENDER_FPS", 24, 12, 60)
TRANSITION = os.getenv("RENDER_TRANSITION", "crossfade").strip().lower()
TRANSITION_SECONDS = _float("RENDER_TRANSITION_SECONDS", 0.5, minimum=0.0)
CAPTION_MODE = os.getenv("CAPTION_MODE", "burn").strip().lower()  # card | burn | both | none
KEN_BURNS = _bool("RENDER_KEN_BURNS", True)
SAFE_AREA = _float("RENDER_SAFE_AREA", 0.06, minimum=0.02)
MAX_SCENES = _int("MAX_SCENES", 6, 2, 12)
MAX_SCENE_SECONDS = _int("MAX_SCENE_SECONDS", 25, 5, 60)
MIN_SCENE_SECONDS = _int("MIN_SCENE_SECONDS", 3, 1, 10)

FONT_DIR = os.getenv("STUDIO_FONT_DIR", "")

# --------------------------------------------------------------------------
# Voice / subtitles
# --------------------------------------------------------------------------
TTS_ENGINE = os.getenv("TTS_ENGINE", "auto").strip().lower()  # auto|espeak|sapi|piper|none
TTS_VOICE_ID = os.getenv("TTS_VOICE_ID", "")
TTS_VOICE_EN = os.getenv("TTS_VOICE_EN", "")
TTS_RATE = _int("TTS_RATE", 175, 80, 400)
TTS_MAX_CHARS = _int("TTS_MAX_CHARS", 900, 50, 5000)
PIPER_MODEL_ID = os.getenv("PIPER_MODEL_ID", "")
PIPER_MODEL_EN = os.getenv("PIPER_MODEL_EN", "")
PIPER_BIN = os.getenv("PIPER_BIN", "piper")

# --------------------------------------------------------------------------
# Media / assets
# --------------------------------------------------------------------------
MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 64, 1, 2048)
MAX_IMAGE_MB = _int("MAX_IMAGE_MB", 16, 1, 256)
MAX_VIDEO_MB = _int("MAX_VIDEO_MB", 128, 1, 4096)
MAX_AUDIO_MB = _int("MAX_AUDIO_MB", 32, 1, 512)
MAX_VIDEO_DURATION = _int("MAX_VIDEO_DURATION_SECONDS", 120, 1, 3600)
MAX_IMAGE_PIXELS = _int("MAX_IMAGE_PIXELS", 40_000_000, 1_000_000, 200_000_000)
STORAGE_LIMIT_MB = _int("STORAGE_LIMIT_MB", 4096, 64, 1_048_576)
ASSET_RETENTION_DAYS = _int("ASSET_RETENTION_DAYS", 90, 1, 3650)
JOB_RETENTION_DAYS = _int("JOB_RETENTION_DAYS", 90, 1, 3650)

# Remote asset import is OFF by default. Even when enabled, only these hosts
# may be contacted and redirects to non-allowlisted hosts are refused.
ALLOW_REMOTE_ASSETS = _bool("ALLOW_REMOTE_ASSETS", False)
ASSET_HOST_ALLOWLIST = _csv("ASSET_HOST_ALLOWLIST")
ASSET_MAX_REDIRECTS = _int("ASSET_MAX_REDIRECTS", 0, 0, 3)

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".webm")
AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".ogg", ".flac")

# --------------------------------------------------------------------------
# API hardening
# --------------------------------------------------------------------------
RATE_LIMIT_PER_MINUTE = _int("RATE_LIMIT_PER_MINUTE", 120, 1, 10000)
MAX_REQUEST_BYTES = _int("MAX_REQUEST_BYTES", 1_048_576, 4096, 16_777_216)
TRUSTED_PROXY_HEADERS = _bool("TRUST_PROXY_HEADERS", False)
AUDIT_LOG = _bool("AUDIT_LOG", True)
CORS_ORIGINS = _csv("CORS_ORIGINS")

API_TITLE = "Hau AI Video Studio"
API_VERSION = "1.0.0-rc2"


def redacted_settings():
    """Operator-facing snapshot that never contains credential material."""
    return {
        "data_dir": str(DATA),
        "harouter_configured": bool(HAROUTER_KEY),
        "harouter_base_url": HAROUTER_URL,
        "default_model": DEFAULT_MODEL,
        "models": list(MODEL_ALLOWLIST),
        "read_token_enabled": bool(READ_TOKEN),
        "max_pending_jobs": MAX_JOBS,
        "tts_engine": TTS_ENGINE,
        "caption_mode": CAPTION_MODE,
        "transition": TRANSITION,
        "render_fps": RENDER_FPS,
        "ffmpeg_threads": FFMPEG_THREADS,
        "allow_remote_assets": ALLOW_REMOTE_ASSETS,
        "storage_limit_mb": STORAGE_LIMIT_MB,
        "rate_limit_per_minute": RATE_LIMIT_PER_MINUTE,
        "api_version": API_VERSION,
    }
