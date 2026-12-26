"""MCP server for Hau AI Video Studio (stdio transport).

Every tool is a thin, validated wrapper over the authenticated REST API. There
is no shell execution, no direct database access and no way to bypass the job
queue: if the API rejects an action, the tool fails.

Configuration (environment, never committed):
    STUDIO_URL         default http://127.0.0.1:8080
    STUDIO_API_TOKEN   required, same token the studio uses

SDK pin: ``mcp==1.29.0`` (FastMCP v1 API). Upstream v2 renamed the server class
to ``MCPServer``; requirements-mcp.txt is bounded below 2 accordingly.
"""
from __future__ import annotations

import os
from typing import Any
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("hau-video-studio")

BASE = os.getenv("STUDIO_URL", "http://127.0.0.1:8080").rstrip("/")
TOKEN = os.environ.get("STUDIO_API_TOKEN", "")
TIMEOUT = float(os.getenv("STUDIO_TIMEOUT", "30"))


class StudioAPIError(RuntimeError):
    """Raised when the studio API rejects a tool call."""

    def __init__(self, status: int, detail: str, code: str | None = None):
        super().__init__(f"Studio API HTTP {status}: {detail}")
        self.status = status
        self.detail = detail
        self.code = code


def call(method: str, path: str, body: Any = None, headers: dict | None = None) -> Any:
    if not TOKEN:
        raise StudioAPIError(401, "STUDIO_API_TOKEN is not set in the MCP environment")
    request_headers = {"Authorization": "Bearer " + TOKEN, **(headers or {})}
    # trust_env=False: an ambient HTTP(S)_PROXY must not silently reroute traffic.
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False) as client:
        response = client.request(method, BASE + "/api/v1" + path, headers=request_headers, json=body)
    if response.status_code >= 400:
        try:
            payload = response.json()
            detail = payload.get("detail", response.text)
            code = payload.get("code")
        except ValueError:
            detail = response.text[:200]
            code = None
        raise StudioAPIError(response.status_code, str(detail)[:300], code)
    if response.status_code == 204 or not response.content:
        return {"ok": True}
    return response.json()


def _uuid(value: str) -> str:
    return str(UUID(value))


# --------------------------------------------------------------------------
# Project creation
# --------------------------------------------------------------------------
@mcp.tool()
def create_project(
    topic: str,
    language: str = "id",
    scenes: int = 3,
    aspect: str = "9:16",
    resolution: str = "720p",
    mode: str = "demo",
    model: str = "",
    voice: str = "none",
    theme: str = "ink",
    tone: str = "neutral",
    audience: str = "",
    objective: str = "",
    storyboard_id: str = "",
    storyboard_version: int = 0,
    asset_ids: list[str] | None = None,
    idempotency_key: str = "",
) -> dict:
    """Queue a new video project.

    Produces AI-assisted motion graphics or licensed-asset composition. This
    studio has no verified native text-to-video provider.
    """
    payload: dict[str, Any] = {
        "topic": topic,
        "language": language,
        "scenes": scenes,
        "aspect": aspect,
        "resolution": resolution,
        "mode": mode,
        "voice": voice,
        "theme": theme,
        "tone": tone,
        "audience": audience,
        "objective": objective,
        "asset_ids": asset_ids or [],
    }
    if model:
        payload["model"] = model
    if storyboard_id:
        payload["storyboard_id"] = _uuid(storyboard_id)
        if storyboard_version:
            payload["storyboard_version"] = storyboard_version
    headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
    return call("POST", "/jobs", payload, headers)


# --------------------------------------------------------------------------
# Storyboards
# --------------------------------------------------------------------------
@mcp.tool()
def generate_storyboard(
    topic: str,
    language: str = "id",
    scenes: int = 3,
    mode: str = "demo",
    model: str = "",
    tone: str = "neutral",
    audience: str = "",
    objective: str = "",
) -> dict:
    """Create a draft storyboard without rendering. Returns a versioned draft."""
    payload: dict[str, Any] = {
        "topic": topic,
        "language": language,
        "scenes": scenes,
        "mode": mode,
        "tone": tone,
        "audience": audience,
        "objective": objective,
    }
    if model:
        payload["model"] = model
    return call("POST", "/storyboards", payload)


@mcp.tool()
def get_storyboard(storyboard_id: str, version: int = 0) -> dict:
    """Fetch a stored storyboard (latest version by default)."""
    query = f"?version={version}" if version else ""
    return call("GET", f"/storyboards/{_uuid(storyboard_id)}{query}")


@mcp.tool()
def update_scene(
    storyboard_id: str,
    index: int,
    heading: str = "",
    body: str = "",
    narration: str = "",
    seconds: int = 0,
    visual: str = "",
    on_screen_text: str = "",
    version: int = 0,
) -> dict:
    """Patch one scene. Creates a new immutable storyboard version."""
    payload = {
        key: value
        for key, value in {
            "heading": heading,
            "body": body,
            "narration": narration,
            "seconds": seconds or None,
            "visual": visual,
            "on_screen_text": on_screen_text,
        }.items()
        if value not in ("", None)
    }
    if not payload:
        raise StudioAPIError(422, "Provide at least one field to change")
    query = f"?version={version}" if version else ""
    return call("PATCH", f"/storyboards/{_uuid(storyboard_id)}/scenes/{int(index)}{query}", payload)


@mcp.tool()
def approve_storyboard(storyboard_id: str, version: int = 0, approved_by: str = "mcp") -> dict:
    """Mark a storyboard version as approved so it can be rendered."""
    query = f"?version={version}" if version else ""
    return call(
        "POST",
        f"/storyboards/{_uuid(storyboard_id)}/approve{query}",
        {"approved": True, "approved_by": approved_by, "note": "approved via MCP"},
    )


# --------------------------------------------------------------------------
# Rendering and jobs
# --------------------------------------------------------------------------
@mcp.tool()
def enqueue_render(
    topic: str,
    storyboard_id: str = "",
    storyboard_version: int = 0,
    language: str = "id",
    scenes: int = 3,
    aspect: str = "9:16",
    resolution: str = "720p",
    voice: str = "none",
    theme: str = "ink",
    asset_ids: list[str] | None = None,
    idempotency_key: str = "",
) -> dict:
    """Queue a render job from a topic or from an approved storyboard."""
    return create_project(
        topic=topic,
        storyboard_id=storyboard_id,
        storyboard_version=storyboard_version,
        language=language,
        scenes=scenes,
        aspect=aspect,
        resolution=resolution,
        voice=voice,
        theme=theme,
        asset_ids=asset_ids,
        idempotency_key=idempotency_key,
    )


@mcp.tool()
def get_job_status(job_id: str) -> dict:
    """Return status, progress, stage and recent events for a job."""
    return call("GET", f"/jobs/{_uuid(job_id)}")


@mcp.tool()
def list_projects(limit: int = 20, status: str = "") -> dict:
    """List recent jobs, optionally filtered by status."""
    query = f"?limit={int(limit)}" + (f"&status={status}" if status else "")
    return call("GET", "/jobs" + query)


@mcp.tool()
def inspect_quality_report(job_id: str) -> dict:
    """Return the QC report for a finished job, including the A/V and caption checks."""
    return call("GET", f"/jobs/{_uuid(job_id)}/artifact/qc")


@mcp.tool()
def retry_failed_job(job_id: str) -> dict:
    """Requeue a failed or cancelled job as a new attempt."""
    return call("POST", f"/jobs/{_uuid(job_id)}/retry")


@mcp.tool()
def cancel_job(job_id: str) -> dict:
    """Request cancellation of a queued or running job."""
    return call("POST", f"/jobs/{_uuid(job_id)}/cancel")


# --------------------------------------------------------------------------
# Assets and system
# --------------------------------------------------------------------------
@mcp.tool()
def list_assets(limit: int = 50, kind: str = "") -> dict:
    """List stored media assets with their licence and provenance metadata."""
    query = f"?limit={int(limit)}" + (f"&kind={kind}" if kind else "")
    return call("GET", "/assets" + query)


@mcp.tool()
def system_health() -> dict:
    """Report worker liveness, queue depth, storage, provider and voice status."""
    return call("GET", "/system/health")


@mcp.tool()
def get_capabilities() -> dict:
    """Report verified model capabilities. Never claims native video generation."""
    return call("GET", "/config")


if __name__ == "__main__":
    mcp.run(transport="stdio")
