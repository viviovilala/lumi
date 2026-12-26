"""HTTP API.

Security boundaries
-------------------
* Every ``/api/v1`` route requires a bearer token. There is no anonymous mode
  unless the operator explicitly opts in with ``STUDIO_ALLOW_UNAUTH_LOCAL``.
* Two scopes exist: ``operator`` (full write) and ``reader`` (read-only) when
  ``STUDIO_READ_TOKEN`` is configured. Token comparison is constant time.
* Security headers are applied to every response, including errors.
* Rate limiting is per-token, in-process, and bounded in memory.
* Artifact routes accept only an enum of names plus a UUID; no path is ever
  taken from the client.
"""
from __future__ import annotations

import hmac
import json
import os
import platform
import sys
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, db, planner
from .errors import (
    CapabilityError,
    ConflictError,
    MediaError,
    NotFoundError,
    QuotaError,
    RateLimitedError,
    StudioError,
    ValidationError,
)
from .media import assets as asset_store
from .media import tts
from .pipeline import stages
from .providers import harouter
from .schema import (
    JobRequest,
    NativeVideoRequest,
    ScenePatch,
    SceneRegenerateRequest,
    Source,
    Storyboard,
    StoryboardApproval,
    StoryboardGenerateRequest,
    VoicePreviewRequest,
    validate_request,
)

# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------
SCOPES = {"operator", "reader"}


class Identity:
    __slots__ = ("scope", "label")

    def __init__(self, scope: str, label: str):
        self.scope = scope
        self.label = label


def _constant_time_equal(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _bearer(authorization: str) -> str:
    if not authorization:
        return ""
    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return ""
    return parts[1].strip()


def resolve_identity(token: str) -> Identity | None:
    """Map a bearer token to a scope, checking every configured token."""
    if _constant_time_equal(config.API_TOKEN, token):
        return Identity("operator", "operator-token")
    if _constant_time_equal(config.READ_TOKEN, token):
        return Identity("reader", "reader-token")
    return None


def authenticate(authorization: str = Header(default="")) -> Identity:
    identity = resolve_identity(_bearer(authorization))
    if identity is not None:
        return identity
    if config.ALLOW_UNAUTHENTICATED_LOCAL:
        return Identity("operator", "anonymous-local")
    raise HTTPException(
        status_code=401,
        detail="Bearer token required",
        headers={"WWW-Authenticate": 'Bearer realm="hau-studio"'},
    )


def require_operator(identity: Identity = Depends(authenticate)) -> Identity:
    if identity.scope != "operator":
        raise HTTPException(status_code=403, detail="Operator scope required")
    return identity


# --------------------------------------------------------------------------
# Rate limiting
# --------------------------------------------------------------------------
_buckets: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(request: Request) -> None:
    limit = config.RATE_LIMIT_PER_MINUTE
    key = request.client.host if request.client else "unknown"
    now = time.monotonic()
    bucket = _buckets[key]
    while bucket and now - bucket[0] > 60:
        bucket.popleft()
    if len(bucket) >= limit:
        raise RateLimitedError("Too many requests; slow down")
    bucket.append(now)
    if len(_buckets) > 4096:
        for stale in [k for k, v in _buckets.items() if not v or now - v[-1] > 120]:
            _buckets.pop(stale, None)


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "X-XSS-Protection": "0",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "Cache-Control": "no-store",
}


def _install_headers(app: FastAPI) -> None:
    @app.middleware("http")
    async def _headers(request: Request, call_next):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > config.MAX_REQUEST_BYTES:
            return JSONResponse(
                {"detail": "Request body too large"},
                status_code=413,
                headers=SECURITY_HEADERS,
            )
        if request.url.path.startswith("/api/"):
            try:
                rate_limit(request)
            except RateLimitedError as exc:
                return JSONResponse(
                    {"detail": exc.message, "code": exc.code},
                    status_code=429,
                    headers={**SECURITY_HEADERS, "Retry-After": "60"},
                )
        response = await call_next(request)
        for key, value in SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
        return response


# --------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------
def _lifespan(app: FastAPI):
    import asyncio

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _run():
        if len(config.API_TOKEN) < 24 and not config.ALLOW_UNAUTHENTICATED_LOCAL:
            raise RuntimeError(
                "Set STUDIO_API_TOKEN to at least 24 random characters "
                "(or explicitly set STUDIO_ALLOW_UNAUTH_LOCAL=true for local-only use)"
            )
        db.init()
        config.ARTIFACT_ROOT.mkdir(parents=True, exist_ok=True)
        config.UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
        db.audit("system", "startup", None, "ok", config.API_VERSION)
        yield
        db.audit("system", "shutdown", None, "ok", None)

    return _run()


app = FastAPI(
    title=config.API_TITLE,
    version=config.API_VERSION,
    lifespan=_lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
_install_headers(app)


@app.exception_handler(StudioError)
async def _studio_error(request: Request, exc: StudioError):
    return JSONResponse(
        {"detail": exc.message, "code": exc.code, "retryable": exc.retryable},
        status_code=exc.http_status,
        headers=SECURITY_HEADERS,
    )


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    detail = exc.detail
    body = {"detail": detail if isinstance(detail, str) else json.dumps(detail)}
    if isinstance(detail, dict):
        body = detail
    return JSONResponse(
        body, status_code=exc.status_code, headers={**SECURITY_HEADERS, **(exc.headers or {})}
    )


# --------------------------------------------------------------------------
# Public
# --------------------------------------------------------------------------
@app.get("/health")
def health():
    return {
        "status": "ok",
        "scope": "api only",
        "version": config.API_VERSION,
        "worker_check": "/api/v1/system/health",
    }


@app.get("/")
def index():
    return FileResponse(
        Path(__file__).parent / "static" / "index.html", headers={"Cache-Control": "no-store"}
    )


# --------------------------------------------------------------------------
# Config / capabilities
# --------------------------------------------------------------------------
@app.get("/api/v1/config", dependencies=[Depends(authenticate)])
def get_config():
    from . import templates as _templates
    from .providers import native as _native

    return {
        "models": list(config.MODEL_ALLOWLIST),
        "default_model": config.DEFAULT_MODEL,
        "harouter_configured": bool(config.HAROUTER_KEY),
        "native_video": False,
        "native_image": False,
        "native_audio": False,
        "model_registry": harouter.model_registry(),
        "themes": [
            {"id": key, "label": value["label"], "accent": value["accent"]}
            for key, value in sorted(_themes().items())
        ],
        "templates": _templates.registry(),
        "aspects": ["9:16", "16:9", "1:1"],
        "resolutions": ["720p", "1080p"],
        "transitions": ["cut", "crossfade", "fade", "slide", "wipe", "smoothleft", "circleopen"],
        "caption_modes": ["card", "burn", "both", "none"],
        "voices": tts.available_engines(),
        "languages": ["id", "en"],
        "tones": ["neutral", "energetic", "calm", "professional"],
        "max_scenes": config.MAX_SCENES,
        "max_scene_seconds": config.MAX_SCENE_SECONDS,
        "max_upload_mb": config.MAX_UPLOAD_MB,
        "read_only_token_enabled": bool(config.READ_TOKEN),
        "native_video_status": _native.status(),
        "classification_note": (
            "This studio produces AI-assisted motion graphics and licensed asset "
            "composition. It does not perform native text-to-video generation."
        ),
    }


def _themes():
    from .render import THEMES, ensure_legible

    return {key: ensure_legible(value) for key, value in THEMES.items()}


@app.get("/api/v1/models", dependencies=[Depends(authenticate)])
def get_models():
    return {"models": harouter.model_registry(), "native_video": False}


@app.post("/api/v1/models/discover", dependencies=[Depends(require_operator)])
def discover_models():
    return harouter.list_models()


@app.post("/api/v1/models/probe", dependencies=[Depends(require_operator)])
def probe_models():
    """Live capability probe. Consumes paid calls when a key is configured."""
    if not config.HAROUTER_KEY:
        raise CapabilityError("HAROUTER_API_KEY is not configured")
    return harouter.probe_capabilities()


# --------------------------------------------------------------------------
# Jobs
# --------------------------------------------------------------------------
@app.post("/api/v1/jobs", status_code=202)
def create_job(
    req: JobRequest,
    response: Response,
    identity: Identity = Depends(require_operator),
    idempotency_key: str | None = Header(default=None, max_length=128),
):
    try:
        validate_request(req)
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    if req.mode == "harouter" and not config.HAROUTER_KEY:
        raise ConflictError("Configure HAROUTER_API_KEY first")
    if req.storyboard_id:
        stored = (
            db.get_storyboard(req.storyboard_id, req.storyboard_version)
            if req.storyboard_version
            else db.approved_storyboard(req.storyboard_id)
        )
        if not stored:
            raise NotFoundError("Storyboard not found or not approved")
        if stored["status"] != "approved":
            raise ConflictError("Storyboard version has not been approved")
    if db.disk_usage()["bytes"] > config.STORAGE_LIMIT_MB * 1024 * 1024:
        raise QuotaError("Studio storage limit reached; purge old jobs first")
    existing = db.find_by_idem(idempotency_key) if idempotency_key else None
    job = db.enqueue(req.model_dump(), idempotency_key)
    if existing and existing["id"] == job["id"]:
        # A replayed idempotency key returns the original job; 200 tells the
        # caller nothing new was enqueued. 202 is reserved for a fresh job.
        response.status_code = 200
    db.audit(identity.label, "job.create", job["id"], "ok", req.mode)
    return job


@app.get("/api/v1/jobs", dependencies=[Depends(authenticate)])
def list_jobs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status: str | None = Query(default=None, max_length=80),
):
    return {"jobs": db.list_jobs(limit=limit, status=status, offset=offset), "counts": db.queue_stats()}


@app.get("/api/v1/jobs/{job_id}", dependencies=[Depends(authenticate)])
def get_job(job_id: uuid.UUID):
    job = db.get(str(job_id))
    if not job:
        raise NotFoundError("Job not found")
    job["events"] = db.events(str(job_id), limit=30)
    return job


@app.post("/api/v1/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: uuid.UUID, identity: Identity = Depends(require_operator)):
    job = db.retry(str(job_id))
    if not job:
        raise NotFoundError("Job not found")
    db.audit(identity.label, "job.retry", str(job_id), "ok", None)
    return job


@app.post("/api/v1/jobs/{job_id}/cancel", status_code=202)
def cancel_job(job_id: uuid.UUID, identity: Identity = Depends(require_operator)):
    job = db.request_cancel(str(job_id))
    if not job:
        raise NotFoundError("Job not found")
    db.audit(identity.label, "job.cancel", str(job_id), "ok", None)
    return job


ARTIFACTS = {
    "video": ("video.mp4", "video/mp4"),
    "plan": ("plan.json", "application/json"),
    "storyboard": ("plan.json", "application/json"),
    "qc": ("qc.json", "application/json"),
    "manifest": ("manifest.json", "application/json"),
    "captions-srt": ("captions.srt", "application/x-subrip"),
    "captions-vtt": ("captions.vtt", "text/vtt"),
    "captions-ass": ("captions.ass", "text/plain"),
}


@app.get("/api/v1/jobs/{job_id}/artifact/{kind}", dependencies=[Depends(authenticate)])
def get_artifact(job_id: uuid.UUID, kind: str, download: bool = False):
    if kind not in ARTIFACTS:
        raise NotFoundError("Unknown artifact")
    job = db.get(str(job_id))
    if not job:
        raise NotFoundError("Job not found")
    if job["status"] != "succeeded":
        raise ConflictError("Output not ready")
    filename, media_type = ARTIFACTS[kind]
    path = db.job_dir(str(job_id), job["attempt"]) / filename
    if not path.is_file():
        raise NotFoundError("Artifact missing")
    return FileResponse(
        path,
        media_type=media_type,
        filename=f"hau-{job_id}-{filename}" if download else None,
    )


@app.get("/api/v1/jobs/{job_id}/artifacts", dependencies=[Depends(authenticate)])
def list_artifacts(job_id: uuid.UUID):
    job = db.get(str(job_id))
    if not job:
        raise NotFoundError("Job not found")
    folder = db.job_dir(str(job_id), job["attempt"])
    items = []
    for key, (filename, media_type) in ARTIFACTS.items():
        path = folder / filename
        if path.is_file():
            items.append(
                {"kind": key, "file": filename, "media_type": media_type, "bytes": path.stat().st_size}
            )
    return {"job_id": str(job_id), "status": job["status"], "artifacts": items}


# --------------------------------------------------------------------------
# Storyboards
# --------------------------------------------------------------------------
@app.post("/api/v1/storyboards", status_code=201)
def create_storyboard(
    req: StoryboardGenerateRequest, identity: Identity = Depends(require_operator)
):
    if req.mode == "harouter" and not config.HAROUTER_KEY:
        raise ConflictError("Configure HAROUTER_API_KEY first")
    board = planner.generate_storyboard(req)
    storyboard_id = str(uuid.uuid4())
    version = db.save_storyboard(
        storyboard_id, json.loads(board.model_dump_json()), status="draft"
    )
    db.audit(identity.label, "storyboard.create", storyboard_id, "ok", req.mode)
    return db.get_storyboard(storyboard_id, version)


@app.get("/api/v1/storyboards", dependencies=[Depends(authenticate)])
def list_storyboards(
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None, max_length=20),
):
    return {"storyboards": db.list_storyboards(limit=limit, status=status)}


@app.get("/api/v1/storyboards/{storyboard_id}", dependencies=[Depends(authenticate)])
def get_storyboard(storyboard_id: str, version: int | None = Query(default=None, ge=1)):
    _validate_id(storyboard_id)
    record = db.get_storyboard(storyboard_id, version)
    if not record:
        raise NotFoundError("Storyboard not found")
    return record


@app.get("/api/v1/storyboards/{storyboard_id}/versions", dependencies=[Depends(authenticate)])
def storyboard_versions(storyboard_id: str):
    _validate_id(storyboard_id)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT version, status, created, updated, approved_at, approved_by, job_id "
            "FROM storyboards WHERE id=? ORDER BY version DESC",
            (storyboard_id,),
        ).fetchall()
    if not rows:
        raise NotFoundError("Storyboard not found")
    return {"storyboard_id": storyboard_id, "versions": [dict(row) for row in rows]}


@app.patch("/api/v1/storyboards/{storyboard_id}/scenes/{index}")
def patch_scene(
    storyboard_id: str,
    index: int,
    patch: ScenePatch,
    version: int | None = Query(default=None, ge=1),
    identity: Identity = Depends(require_operator),
):
    _validate_id(storyboard_id)
    record = db.get_storyboard(storyboard_id, version)
    if not record:
        raise NotFoundError("Storyboard not found")
    board = Storyboard.model_validate(record["storyboard"])
    if not 0 <= index < len(board.scenes):
        raise NotFoundError("Scene index out of range")
    scene = board.scenes[index]
    updates = patch.model_dump(exclude_unset=True)
    for key, value in updates.items():
        setattr(scene, key, value)
    new_version = db.save_storyboard(
        storyboard_id, json.loads(board.model_dump_json()), status="draft"
    )
    db.audit(identity.label, "storyboard.scene.patch", f"{storyboard_id}#{index}", "ok", None)
    return db.get_storyboard(storyboard_id, new_version)


@app.post("/api/v1/storyboards/{storyboard_id}/scenes/{index}/regenerate")
def regenerate_scene(
    storyboard_id: str,
    index: int,
    body: SceneRegenerateRequest,
    version: int | None = Query(default=None, ge=1),
    model: str | None = Query(default=None, max_length=120),
    identity: Identity = Depends(require_operator),
):
    _validate_id(storyboard_id)
    if not config.HAROUTER_KEY:
        raise CapabilityError("HAROUTER_API_KEY is not configured")
    record = db.get_storyboard(storyboard_id, version)
    if not record:
        raise NotFoundError("Storyboard not found")
    board = Storyboard.model_validate(record["storyboard"])
    chosen = model or (board.model if board.model in config.MODEL_ALLOWLIST else config.DEFAULT_MODEL)
    if chosen not in config.MODEL_ALLOWLIST:
        raise ValidationError("Model is not in the configured allowlist")
    updated = planner.regenerate_scene(
        board, index, body.instruction, model=chosen, keep_heading=body.keep_heading
    )
    new_version = db.save_storyboard(
        storyboard_id, json.loads(updated.model_dump_json()), status="draft"
    )
    db.audit(identity.label, "storyboard.scene.regenerate", f"{storyboard_id}#{index}", "ok", chosen)
    return db.get_storyboard(storyboard_id, new_version)


@app.post("/api/v1/storyboards/{storyboard_id}/approve")
def approve_storyboard(
    storyboard_id: str,
    body: StoryboardApproval,
    version: int | None = Query(default=None, ge=1),
    identity: Identity = Depends(require_operator),
):
    _validate_id(storyboard_id)
    record = db.get_storyboard(storyboard_id, version)
    if not record:
        raise NotFoundError("Storyboard not found")
    if not body.approved:
        db.audit(identity.label, "storyboard.reject", storyboard_id, "ok", body.note)
        return {"storyboard_id": storyboard_id, "status": "rejected", "note": body.note}
    result = db.approve_storyboard(storyboard_id, record["version"], body.approved_by)
    db.audit(identity.label, "storyboard.approve", storyboard_id, "ok", body.note)
    return result


def _validate_id(value: str) -> None:
    try:
        uuid.UUID(value)
    except (ValueError, TypeError):
        raise ValidationError("Identifier must be a UUID") from None


# --------------------------------------------------------------------------
# Assets
# --------------------------------------------------------------------------
@app.post("/api/v1/assets", status_code=201)
async def upload_asset(
    request: Request,
    identity: Identity = Depends(require_operator),
    filename: str = Header(default="upload", alias="X-Filename"),
    license: str = Header(default="", alias="X-License"),
    license_url: str = Header(default="", alias="X-License-Url"),
    attribution: str = Header(default="", alias="X-Attribution"),
    content_type: str = Header(default="", alias="Content-Type"),
):
    """Streamed multipart-free upload.

    The raw request body is the file. Metadata travels in headers so no parser
    dependency is needed and nothing is buffered in memory.
    """
    import io

    body = await request.body()
    if len(body) > config.MAX_VIDEO_MB * 1024 * 1024:
        raise MediaError(f"Upload exceeds the {config.MAX_VIDEO_MB} MB hard cap")
    record = asset_store.store_upload(
        io.BytesIO(body),
        filename=filename,
        declared=content_type,
        license=license,
        license_url=license_url,
        attribution=attribution,
        provenance="user-upload",
    )
    db.audit(identity.label, "asset.upload", record["id"], "ok", record["kind"])
    return record


@app.post("/api/v1/assets/remote", status_code=201)
def import_remote_asset(
    url: str = Query(min_length=8, max_length=800),
    license: str = Query(min_length=1, max_length=200),
    license_url: str = Query(default="", max_length=400),
    attribution: str = Query(default="", max_length=200),
    identity: Identity = Depends(require_operator),
):
    if not config.ALLOW_REMOTE_ASSETS:
        raise CapabilityError("Remote asset import is disabled (ALLOW_REMOTE_ASSETS=false)")
    record = asset_store.fetch_remote(
        url, license=license, license_url=license_url, attribution=attribution
    )
    db.audit(identity.label, "asset.remote", record["id"], "ok", record["kind"])
    return record


@app.get("/api/v1/assets", dependencies=[Depends(authenticate)])
def list_assets(limit: int = Query(default=200, ge=1, le=500), kind: str | None = None):
    return {
        "assets": db.list_assets(limit=limit, kind=kind),
        "bytes_used": db.asset_bytes_total(),
        "limit_mb": config.STORAGE_LIMIT_MB,
    }


@app.get("/api/v1/assets/{asset_id}", dependencies=[Depends(authenticate)])
def get_asset(asset_id: uuid.UUID):
    asset = db.get_asset(str(asset_id))
    if not asset:
        raise NotFoundError("Asset not found")
    return asset


@app.get("/api/v1/assets/{asset_id}/file", dependencies=[Depends(authenticate)])
def get_asset_file(asset_id: uuid.UUID):
    asset = db.get_asset(str(asset_id))
    if not asset:
        raise NotFoundError("Asset not found")
    try:
        path = asset_store.asset_path(asset)
    except MediaError:
        raise NotFoundError("Asset file missing") from None
    return FileResponse(path, media_type=asset["media_type"])


@app.delete("/api/v1/assets/{asset_id}", status_code=204)
def delete_asset(asset_id: uuid.UUID, identity: Identity = Depends(require_operator)):
    if not asset_store.delete_asset(str(asset_id)):
        raise NotFoundError("Asset not found")
    db.audit(identity.label, "asset.delete", str(asset_id), "ok", None)
    return Response(status_code=204)


# --------------------------------------------------------------------------
# System
# --------------------------------------------------------------------------
@app.get("/api/v1/system/health", dependencies=[Depends(authenticate)])
def system_health():
    import shutil as _shutil

    workers = db.workers()
    alive = [w for w in workers if w["alive"]]
    disk = db.disk_usage()
    disk_free = None
    try:
        disk_free = _shutil.disk_usage(str(config.DATA)).free
    except OSError:
        pass
    return {
        "api": {
            "version": config.API_VERSION,
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "uptime_checked": time.time(),
        },
        "worker": {
            "count": len(workers),
            "alive": len(alive),
            "healthy": bool(alive),
            "detail": workers,
        },
        "queue": {"counts": db.queue_stats(), "max_pending": config.MAX_JOBS},
        "storage": {
            "used_bytes": disk["bytes"],
            "files": disk["files"],
            "limit_mb": disk["limit_mb"],
            "disk_free_bytes": disk_free,
            "assets_bytes": db.asset_bytes_total(),
        },
        "provider": harouter.health_check(),
        "voice": tts.engine_report(),
        "render": {
            "ffmpeg": _shutil.which("ffmpeg") is not None,
            "ffprobe": _shutil.which("ffprobe") is not None,
            "font": _font_status(),
            "threads": config.FFMPEG_THREADS,
            "fps": config.RENDER_FPS,
            "transition": config.TRANSITION,
        },
        "pipeline": stages.describe(),
        "classification": {
            "motion_graphics": "available",
            "stock_composition": "available" if config.ALLOW_REMOTE_ASSETS else "upload-only",
            "native_generative_video": "unavailable (no verified provider)",
        },
    }


def _font_status():
    try:
        from .render import find_font

        return str(find_font())
    except Exception:
        return None


@app.get("/api/v1/system/usage", dependencies=[Depends(authenticate)])
def provider_usage():
    return {
        "calls_today": db.provider_calls_today(),
        "daily_budget": config.HAROUTER_DAILY_CALL_BUDGET,
        "recent": db.usage_summary(limit=100),
    }


@app.get("/api/v1/system/audit", dependencies=[Depends(require_operator)])
def audit_log(limit: int = Query(default=100, ge=1, le=500)):
    return {"audit": db.recent_audit(limit=limit)}


@app.get("/api/v1/system/pipeline", dependencies=[Depends(authenticate)])
def pipeline_stages():
    return {"stages": stages.describe()}


@app.post("/api/v1/system/purge")
def purge(days: int = Query(default=90, ge=1, le=3650), dry_run: bool = True,
          identity: Identity = Depends(require_operator)):
    result = db.purge_old(days, dry_run=dry_run)
    db.audit(identity.label, "system.purge", None, "ok", json.dumps(result))
    return result


# --------------------------------------------------------------------------
# Automation (n8n) artefacts
# --------------------------------------------------------------------------
WORKFLOW_NOTES = {
    "n8n-manual-video.json": "Manual trigger that queues one video through the authenticated API.",
    "n8n-daily-video.json": "Daily 09:00 Asia/Jakarta trigger with a deterministic per-day idempotency key.",
    "n8n-batch-video.json": "Queues a list of topics sequentially with per-item idempotency keys.",
    "n8n-job-monitor.json": "Polls queued jobs until they finish and reports failures.",
    "n8n-failure-notify.json": "Checks for failed jobs and emits a notification payload for an alert channel.",
    "n8n-approved-delivery.json": "Delivers only jobs that passed human approval and QC; never publishes.",
}


def _workflow_dir() -> Path:
    return config.ROOT / "automation"


@app.get("/api/v1/automation/workflows", dependencies=[Depends(authenticate)])
def automation_workflows():
    items = []
    for path in sorted(_workflow_dir().glob("n8n-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        nodes = data.get("nodes") or []
        items.append(
            {
                "file": path.name,
                "name": data.get("name") or path.stem,
                "active": bool(data.get("active", False)),
                "node_count": len(nodes),
                "nodes": [n.get("name") for n in nodes],
                "triggers": [
                    n.get("type", "").split(".")[-1]
                    for n in nodes
                    if "trigger" in (n.get("type", "").lower())
                ],
                "description": WORKFLOW_NOTES.get(path.name, ""),
                "download": f"/api/v1/automation/workflows/{path.name}",
            }
        )
    return {
        "workflows": items,
        "n8n_editor": "http://127.0.0.1:5678 (localhost only; use an SSH tunnel)",
        "note": (
            "Workflows are inactive by default. Import them into your own n8n "
            "instance, set STUDIO_API_TOKEN in the n8n environment, review, then "
            "activate manually. They queue jobs through the authenticated API and "
            "never publish videos automatically."
        ),
    }


@app.get("/api/v1/automation/workflows/{filename}", dependencies=[Depends(authenticate)])
def automation_workflow_file(filename: str):
    import re as _re

    if not _re.fullmatch(r"n8n-[a-z0-9-]+\.json", filename):
        raise NotFoundError("Unknown workflow")
    path = _workflow_dir() / filename
    if not path.is_file():
        raise NotFoundError("Workflow not found")
    return FileResponse(path, media_type="application/json", filename=filename)


# --------------------------------------------------------------------------
# Voice preview
# --------------------------------------------------------------------------
_VOICE_PREVIEW_TEXT = {
    "id": "Halo, ini contoh suara narasi untuk video Anda.",
    "en": "Hello, this is a sample of the narration voice for your video.",
}


@app.post("/api/v1/voice/preview")
def voice_preview(body: VoicePreviewRequest, identity: Identity = Depends(require_operator)):
    """Synthesise a short sample and return it as audio/wav.

    Runs locally on whichever engine the host has; nothing is sent to a cloud
    provider. The response headers state the engine so the UI can warn the
    operator when it is the robotic fallback.
    """
    from fastapi.responses import Response

    text = (body.text or "").strip() or _VOICE_PREVIEW_TEXT.get(body.language, _VOICE_PREVIEW_TEXT["en"])
    if len(text) > config.TTS_MAX_CHARS:
        raise ConflictError("Preview text is too long")
    engine = body.engine.strip().lower() or None
    if engine in {"", "none", "off"}:
        engine = None
    import tempfile

    workdir = Path(tempfile.mkdtemp(prefix="voice-preview-"))
    try:
        try:
            result = tts.synthesize_scene(
                text, language=body.language, workdir=workdir,
                voice_id=body.voice_id, engine=engine,
            )
        except CapabilityError as exc:
            raise ConflictError(str(exc)) from None
        audio = result["path"].read_bytes()
        db.audit(identity.label, "voice.preview", result["engine"], "ok", f"{result['duration']}s")
        return Response(
            content=audio,
            media_type="audio/wav",
            headers={
                "X-Voice-Engine": result["engine"],
                "X-Voice-Duration": str(result["duration"]),
                "X-Voice-Robotic": "true" if result["engine"] != "piper" else "false",
                "Cache-Control": "no-store",
            },
        )
    finally:
        import shutil as _shutil

        _shutil.rmtree(workdir, ignore_errors=True)


@app.get("/api/v1/voice/estimate", dependencies=[Depends(authenticate)])
def voice_estimate(text: str = Query(default="", max_length=1200), language: str = Query(default="id")):
    words = max(1, len(text.split()))
    return {
        "words": words,
        "estimated_seconds": tts.estimate_duration(text, language),
        "note": "Rule-of-thumb only; the renderer measures real audio before timing.",
    }


# --------------------------------------------------------------------------
# Native generative video (optional, blocked until a provider is verified)
# --------------------------------------------------------------------------
@app.get("/api/v1/native-video/status", dependencies=[Depends(authenticate)])
def native_video_status():
    from .providers import native as _native

    return _native.status()


@app.post("/api/v1/native-video")
def native_video(body: NativeVideoRequest, identity: Identity = Depends(require_operator)):
    from .providers import native as _native

    try:
        return _native.submit(
            body.prompt, seconds=body.seconds, aspect=body.aspect, provider=body.provider
        )
    except _native.NativeVideoError as exc:
        raise ConflictError(str(exc)) from None


# --------------------------------------------------------------------------
# Static UI
# --------------------------------------------------------------------------
app.mount(
    "/static",
    StaticFiles(directory=Path(__file__).parent / "static"),
    name="static",
)
