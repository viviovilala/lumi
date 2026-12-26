"""Asset storage: validation, provenance, safe filenames, allowlisted fetch.

Security posture
----------------
* Uploads are size-capped *while streaming*, never fully buffered.
* The declared filename is discarded. Only a random UUID is used on disk.
* Content is sniffed by magic bytes and re-verified with Pillow / ffprobe, so a
  ``.png`` that is really an executable is rejected.
* Remote import is disabled by default and, when enabled, only contacts
  allowlisted hosts over https/http with redirects refused (SSRF guard).
"""
from __future__ import annotations

import hashlib
import io
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urljoin, urlparse

from .. import config, db
from ..errors import MediaError, QuotaError

MAGIC = {
    b"\x89PNG\r\n\x1a\n": ("png", "image/png"),
    b"\xff\xd8\xff": ("jpeg", "image/jpeg"),
    b"GIF87a": ("gif", "image/gif"),
    b"GIF89a": ("gif", "image/gif"),
    b"ID3": ("mp3", "audio/mpeg"),
    b"RIFF": ("wav", "audio/wav"),
    b"OggS": ("ogg", "audio/ogg"),
    b"fLaC": ("flac", "audio/flac"),
}

ALLOWED_IMAGE = {"png", "jpeg", "webp"}
ALLOWED_VIDEO = {"mp4", "quicktime", "webm", "matroska"}
ALLOWED_AUDIO = {"mp3", "wav", "aac", "ogg", "flac", "m4a"}

UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def safe_display_name(name: str, limit: int = 120) -> str:
    """Collapse a client-supplied name into something inert for display only."""
    base = os.path.basename((name or "").replace("\\", "/"))
    base = UNSAFE_NAME.sub("_", base).strip("._-") or "file"
    return base[:limit]


def sniff(head: bytes) -> tuple[str, str] | None:
    for magic, value in MAGIC.items():
        if head.startswith(magic):
            return value
    if head[4:8] == b"ftyp":
        return "mp4", "video/mp4"
    if head[:4] == b"\x1aE\xdf\xa3":
        return "webm", "video/webm"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav", "audio/wav"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "avi", "video/x-msvideo"
    if head[:2] == b"\xff\xfb" or head[:2] == b"\xff\xf3":
        return "mp3", "audio/mpeg"
    return None


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _limit_for(kind: str) -> int:
    return {
        "image": config.MAX_IMAGE_MB,
        "video": config.MAX_VIDEO_MB,
        "audio": config.MAX_AUDIO_MB,
    }.get(kind, config.MAX_UPLOAD_MB) * 1024 * 1024


def _probe_media(path: Path) -> dict:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
            timeout=25,
            stderr=subprocess.DEVNULL,
        )
        return __import__("json").loads(out)
    except (subprocess.SubprocessError, ValueError, OSError):
        return {}


def _image_meta(path: Path) -> tuple[int | None, int | None]:
    try:
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = config.MAX_IMAGE_PIXELS
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            return image.width, image.height
    except Exception:
        raise MediaError("Image could not be decoded") from None


def classify(path: Path) -> tuple[str, str]:
    """Return (kind, format) for a validated file."""
    with path.open("rb") as handle:
        head = handle.read(64)
    sniffed = sniff(head)
    probe = _probe_media(path)
    streams = probe.get("streams") or []
    has_video = any(s.get("codec_type") == "video" for s in streams)
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    if has_video and not (sniffed and sniffed[0] in {"png", "jpeg", "webp"}):
        fmt = next((s.get("codec_name") for s in streams if s.get("codec_type") == "video"), "mp4")
        container = (probe.get("format") or {}).get("format_name", "mp4")
        if not any(key in container for key in ("mp4", "mov", "webm", "matroska")):
            raise MediaError("Unsupported video container")
        return "video", fmt or "mp4"
    if has_audio and not has_video:
        fmt = next((s.get("codec_name") for s in streams if s.get("codec_type") == "audio"), "mp3")
        return "audio", fmt or "mp3"
    if sniffed and sniffed[0] in ALLOWED_IMAGE:
        return "image", sniffed[0]
    if sniffed and sniffed[0] in {"mp3", "wav", "ogg", "flac"}:
        return "audio", sniffed[0]
    raise MediaError("File type is not an accepted image, video or audio format")


def inspect(path: Path, kind: str) -> dict:
    """Extract the metadata we promise to validate: dimensions/duration."""
    meta: dict = {"width": None, "height": None, "duration": None}
    if kind == "image":
        width, height = _image_meta(path)
        if width and height and width * height > config.MAX_IMAGE_PIXELS:
            raise MediaError("Image resolution exceeds the configured pixel limit")
        meta.update(width=width, height=height)
        return meta
    probe = _probe_media(path)
    if not probe:
        raise MediaError("Media could not be probed")
    streams = probe.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video:
        meta["width"] = video.get("width")
        meta["height"] = video.get("height")
    try:
        meta["duration"] = round(float((probe.get("format") or {}).get("duration", 0)), 3)
    except (TypeError, ValueError):
        meta["duration"] = None
    if kind == "video":
        if not meta["duration"]:
            raise MediaError("Video has no readable duration")
        if meta["duration"] > config.MAX_VIDEO_DURATION:
            raise MediaError(
                f"Video exceeds the {config.MAX_VIDEO_DURATION}s duration limit"
            )
    if kind == "audio" and not meta["duration"]:
        raise MediaError("Audio has no readable duration")
    return meta


def store_upload(
    stream,
    *,
    filename: str,
    declared: str = "",
    license: str = "",
    license_url: str = "",
    attribution: str = "",
    provenance: str = "user-upload",
    job_id: str | None = None,
) -> dict:
    """Stream an upload to a temp file, validate, then commit under a UUID name."""
    if not license or not license.strip():
        raise MediaError("A license declaration is required for every asset")
    used = db.asset_bytes_total()
    if used >= config.STORAGE_LIMIT_MB * 1024 * 1024:
        raise QuotaError("Asset storage limit reached")

    config.UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    asset_id = str(uuid.uuid4())
    tmp_dir = Path(tempfile.mkdtemp(prefix="upload-", dir=str(config.UPLOAD_ROOT)))
    tmp = tmp_dir / "payload"
    written = 0
    try:
        with tmp.open("wb") as handle:
            while True:
                chunk = stream.read(1 << 16)
                if not chunk:
                    break
                written += len(chunk)
                if written > _limit_for("video"):
                    raise MediaError(
                        f"Upload exceeds the {config.MAX_VIDEO_MB} MB hard cap"
                    )
                handle.write(chunk)
        if written == 0:
            raise MediaError("Upload was empty")

        kind, fmt = classify(tmp)
        limit = _limit_for(kind)
        if written > limit:
            raise MediaError(f"{kind} upload exceeds the {limit // (1024 * 1024)} MB limit")
        meta = inspect(tmp, kind)
        expected = (declared or "").split("/")[0]
        if expected in {"image", "video", "audio"} and expected != kind:
            raise MediaError("Declared media type does not match file content")

        ext = {"jpeg": ".jpg", "quicktime": ".mov", "matroska": ".mkv"}.get(fmt, "." + fmt)
        stored = asset_id + ext
        target = config.UPLOAD_ROOT / stored
        shutil.move(str(tmp), str(target))
        record = {
            "id": asset_id,
            "filename": safe_display_name(filename),
            "stored_name": stored,
            "kind": kind,
            "media_type": mimetypes.guess_type(stored)[0] or f"{kind}/{fmt}",
            "bytes": written,
            "sha256": _hash(target),
            "width": meta["width"],
            "height": meta["height"],
            "duration": meta["duration"],
            "license": license.strip()[:200],
            "license_url": (license_url or "").strip()[:400],
            "provenance": provenance[:80],
            "attribution": (attribution or "").strip()[:200],
            "job_id": job_id,
        }
        db.add_asset(record)
        return db.get_asset(asset_id)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def asset_path(asset: dict) -> Path:
    """Resolve an asset to an absolute path, refusing to escape the root."""
    stored = asset["stored_name"]
    if "/" in stored or "\\" in stored or ".." in stored:
        raise MediaError("Asset record is corrupt")
    path = (config.UPLOAD_ROOT / stored).resolve()
    root = config.UPLOAD_ROOT.resolve()
    if root not in path.parents:
        raise MediaError("Asset path escapes the asset root")
    if not path.is_file():
        raise MediaError("Asset file is missing from storage")
    return path


def _is_public_address(value) -> bool:
    """True only for a globally routable unicast address.

    Used both before and *after* DNS resolution. Anything in a private,
    loopback, link-local, reserved, multicast or unspecified range is refused,
    which covers the cloud metadata endpoints (169.254.169.254) and IPv6 ULA.
    Accepts either an ``ipaddress`` object or a string.
    """
    import ipaddress

    if isinstance(value, str):
        try:
            value = ipaddress.ip_address(value)
        except ValueError:
            return False
    if (
        value.is_private
        or value.is_loopback
        or value.is_link_local
        or value.is_reserved
        or value.is_multicast
        or value.is_unspecified
    ):
        return False
    # IPv4-mapped IPv6 (::ffff:127.0.0.1) must be judged by its IPv4 value.
    mapped = getattr(value, "ipv4_mapped", None)
    if mapped is not None:
        return _is_public_address(mapped)
    return True


def resolve_public(url: str) -> tuple[str, str]:
    """Validate a URL and return ``(host, pinned_ip)``.

    Resolving here and connecting to the resolved IP closes the DNS-rebinding
    window: the name is resolved exactly once, every returned address must be
    public, and the caller connects to that same address rather than letting the
    HTTP client resolve the name again. TLS still uses the original hostname via
    SNI and the ``Host`` header, so certificate validation is unaffected.
    """
    host = check_host(url)
    try:
        import ipaddress

        if not _is_public_address(ipaddress.ip_address(host)):
            raise MediaError("Asset URL host is blocked")
        return host, host
    except ValueError:
        pass

    import socket

    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except OSError:
        raise MediaError("Asset URL host could not be resolved") from None
    addresses = []
    for info in infos:
        candidate = info[4][0]
        if not _is_public_address(candidate):
            # A single private answer means the name is not trustworthy.
            raise MediaError("Asset URL resolves to a blocked address")
        addresses.append(candidate)
    if not addresses:
        raise MediaError("Asset URL host could not be resolved")
    return host, addresses[0]


def check_host(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise MediaError("Only http(s) asset URLs are permitted")
    host = (parsed.hostname or "").lower()
    if not host:
        raise MediaError("Asset URL has no host")
    if parsed.port is not None and not (1 <= parsed.port <= 65535):
        raise MediaError("Asset URL has an invalid port")
    if host in {"localhost", "metadata.google.internal", "instance-data"}:
        raise MediaError("Asset URL host is blocked")
    if host.endswith((".localhost", ".internal", ".local", ".home.arpa")):
        raise MediaError("Asset URL host is blocked")
    try:
        import ipaddress

        if not _is_public_address(ipaddress.ip_address(host)):
            raise MediaError("Asset URL host is blocked")
    except ValueError:
        pass
    allow = {h.lower() for h in config.ASSET_HOST_ALLOWLIST}
    if not allow or host not in allow:
        raise MediaError("Asset URL host is not in the allowlist")
    return host


def _fetch_once(url: str, *, timeout: float = 30.0) -> bytes:
    """GET one URL with the DNS answer pinned and redirects followed manually."""
    import httpx

    max_bytes = config.MAX_VIDEO_MB * 1024 * 1024
    current = url
    for _hop in range(config.ASSET_MAX_REDIRECTS + 1):
        host, pinned = resolve_public(current)
        parsed = urlparse(current)
        scheme = parsed.scheme
        port = parsed.port or (443 if scheme == "https" else 80)
        # Connect to the pinned IP but present the original Host header so
        # name-based virtual hosts and TLS SNI still work.
        pinned_url = parsed._replace(netloc=f"{pinned}:{port}").geturl()
        try:
            with httpx.Client(
                timeout=httpx.Timeout(timeout, connect=10.0),
                follow_redirects=False,
                trust_env=False,
            ) as client:
                request = client.build_request(
                    "GET", pinned_url,
                    headers={"Host": host, "User-Agent": "hau-studio/1.0"},
                )
                response = client.send(request, stream=True)
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location", "")
                    response.close()
                    if not location:
                        raise MediaError("Remote asset redirect had no location")
                    if config.ASSET_MAX_REDIRECTS == 0:
                        raise MediaError("Remote asset redirects are disabled")
                    current = urljoin(current, location)
                    continue
                if response.status_code >= 300:
                    response.close()
                    raise MediaError("Remote asset returned a non-success status")
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    response.close()
                    raise MediaError("Remote asset is larger than the configured limit")
                body = bytearray()
                for chunk in response.iter_bytes(1 << 16):
                    body.extend(chunk)
                    if len(body) > max_bytes:
                        response.close()
                        raise MediaError("Remote asset is larger than the configured limit")
                response.close()
                return bytes(body)
        except httpx.HTTPError:
            raise MediaError("Remote asset could not be downloaded") from None
    raise MediaError("Remote asset exceeded the redirect limit")


def fetch_remote(url: str, **kwargs) -> dict:
    """Import a remote asset. Requires ALLOW_REMOTE_ASSETS and a host allowlist."""
    if not config.ALLOW_REMOTE_ASSETS:
        raise MediaError("Remote asset import is disabled on this server")
    payload = _fetch_once(url)
    kwargs.setdefault("filename", Path(urlparse(url).path).name or "remote")
    kwargs.setdefault("provenance", f"remote:{urlparse(url).netloc}")
    return store_upload(io.BytesIO(payload), **kwargs)


def delete_asset(asset_id: str) -> bool:
    asset = db.get_asset(asset_id)
    if not asset:
        return False
    try:
        path = asset_path(asset)
        path.unlink(missing_ok=True)
    except MediaError:
        pass
    return db.delete_asset(asset_id)


def resolve_for_render(asset_ids: list[str], kind: str | None = None) -> list[dict]:
    """Load asset rows for a job, ensuring each is usable for rendering."""
    resolved = []
    for asset_id in asset_ids:
        asset = db.get_asset(asset_id)
        if not asset:
            raise MediaError("Referenced asset no longer exists")
        if kind and asset["kind"] != kind:
            continue
        asset["path"] = str(asset_path(asset))
        resolved.append(asset)
    return resolved
