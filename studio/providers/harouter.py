"""HAROUTER (OpenAI-compatible) chat provider adapter.

Scope and honesty
-----------------
The adapter speaks exactly one protocol: ``POST {base}/chat/completions`` plus
``GET {base}/models`` for discovery. There is **no** verified evidence that any
model on this provider generates video, images or audio, so the capability
registry below records ``video=False`` for every entry and the pipeline never
attempts a native video call.

Failure classification
----------------------
* 401/403 -> ``provider_auth`` (not retryable)
* 404 model -> ``provider_model_missing`` (not retryable)
* 429 -> ``provider_rate_limited`` (retryable, honours Retry-After)
* 5xx -> ``provider_error`` (retryable, exponential backoff)
* read/connect timeout -> ``provider_timeout`` (retryable)
* unusable JSON payload -> ``provider_schema_invalid`` (retryable once)
"""
from __future__ import annotations

import json
import os
import random
import re
import time
from dataclasses import dataclass, field

import httpx

from .. import config, db
from ..errors import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderSchemaError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

# --------------------------------------------------------------------------
# Capability registry
# --------------------------------------------------------------------------
# Everything here is *unverified assumption* unless a live probe confirmed it.
# The safe default for every generative modality is False.
CAPABILITIES = {
    "deepseek-v4.1-flash-1214": {"chat": True, "json": "unverified", "vision": "unverified",
                                  "image": False, "audio": False, "video": False},
    "deepseek-v4.1-flash-1017": {"chat": True, "json": "unverified", "vision": "unverified",
                                  "image": False, "audio": False, "video": False},
    "glm-5.3": {"chat": True, "json": "unverified", "vision": "unverified",
                "image": False, "audio": False, "video": False},
    "nemotron-3.5-super-vl": {"chat": True, "json": "unverified", "vision": "likely",
                              "image": False, "audio": False, "video": False},
    "sensenova-6.9-flash": {"chat": True, "json": "unverified", "vision": "unverified",
                            "image": False, "audio": False, "video": False},
    "Mercury-3": {"chat": True, "json": "unverified", "vision": "unverified",
                  "image": False, "audio": False, "video": False},
    "solar-mini-4.5": {"chat": True, "json": "unverified", "vision": "unverified",
                       "image": False, "audio": False, "video": False},
    "subq-savant-1.5": {"chat": True, "json": "unverified", "vision": "unverified",
                        "image": False, "audio": False, "video": False},
}

UNKNOWN_CAPABILITY = {"chat": "unverified", "json": "unverified", "vision": "unverified",
                      "image": False, "audio": False, "video": False}


def capabilities(model: str) -> dict:
    return dict(CAPABILITIES.get(model, UNKNOWN_CAPABILITY))


def _client(**kwargs):
    """httpx client that ignores ambient proxy env vars (deterministic in tests)."""
    return httpx.Client(follow_redirects=False, trust_env=False, **kwargs)


def _timeout():
    return httpx.Timeout(config.HAROUTER_TIMEOUT, connect=config.HAROUTER_CONNECT_TIMEOUT)


@dataclass
class ChatResult:
    content: str
    model: str
    usage: dict = field(default_factory=dict)
    latency_ms: int = 0
    finish_reason: str | None = None
    attempts: int = 1
    status: int = 200

    @property
    def json_text(self) -> str:
        return self.content


def _redact(text: str) -> str:
    """Strip anything that looks like a bearer token from an error string."""
    if not text:
        return ""
    text = re.sub(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}", "bearer ***", text)
    text = re.sub(r"(?i)(api[_-]?key|token)\s*[=:]\s*\S+", r"\1=***", text)
    return text[:300]


def _classify_status(status: int, body: str) -> ProviderError:
    snippet = _redact(body)
    if status in (401, 403):
        return ProviderAuthError("Provider rejected the credentials")
    if status == 404:
        return ProviderError("Model or endpoint not found", retryable=False)
    if status == 429:
        return ProviderRateLimitError("Provider rate limit reached")
    if 400 <= status < 500:
        return ProviderError(f"Provider rejected the request (HTTP {status}): {snippet}",
                             retryable=False)
    return ProviderError(f"Provider error HTTP {status}: {snippet}", retryable=True)


def _backoff(attempt: int, retry_after: float | None) -> float:
    if retry_after:
        return min(retry_after, 30.0)
    base = config.HAROUTER_BACKOFF * (2 ** attempt)
    return min(base + random.uniform(0, 0.4), 20.0)


def chat(
    messages: list[dict],
    *,
    model: str,
    stage: str = "chat",
    temperature: float | None = None,
    max_tokens: int | None = None,
    json_mode: bool = False,
    timeout: float | None = None,
    transport=None,
) -> ChatResult:
    """Call ``/chat/completions`` with bounded retries and usage telemetry."""
    if not config.HAROUTER_KEY:
        raise ProviderAuthError("HAROUTER_API_KEY is not configured")
    if config.HAROUTER_DAILY_CALL_BUDGET and db.provider_calls_today() >= config.HAROUTER_DAILY_CALL_BUDGET:
        raise ProviderRateLimitError("Daily provider call budget exhausted")

    payload = {
        "model": model,
        "messages": messages,
        "temperature": config.HAROUTER_TEMPERATURE if temperature is None else temperature,
        "max_tokens": config.HAROUTER_MAX_TOKENS if max_tokens is None else max_tokens,
        "stream": False,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": "Bearer " + config.HAROUTER_KEY,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    last_error: ProviderError | None = None
    attempts = 0
    total_attempts = max(1, config.HAROUTER_MAX_RETRIES + 1)
    started = time.perf_counter()

    for attempt in range(total_attempts):
        attempts = attempt + 1
        t0 = time.perf_counter()
        try:
            kwargs = {"timeout": httpx.Timeout(timeout or config.HAROUTER_TIMEOUT,
                                               connect=config.HAROUTER_CONNECT_TIMEOUT)}
            if transport is not None:
                kwargs["transport"] = transport
            with _client(**kwargs) as client:
                response = client.post(
                    config.HAROUTER_URL + "/chat/completions",
                    headers=headers,
                    json=payload,
                )
            latency = int((time.perf_counter() - t0) * 1000)

            if response.status_code >= 400:
                error = _classify_status(response.status_code, response.text)
                db.record_usage(model, stage, False, response.status_code, latency,
                                None, error.code)
                if not error.retryable or attempt == total_attempts - 1:
                    raise error
                retry_after = None
                try:
                    retry_after = float(response.headers.get("retry-after", ""))
                except (TypeError, ValueError):
                    retry_after = None
                time.sleep(_backoff(attempt, retry_after))
                last_error = error
                continue

            data = response.json()
            content = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            finish = data["choices"][0].get("finish_reason")
            db.record_usage(model, stage, True, response.status_code, latency, usage, None)
            return ChatResult(
                content=content if isinstance(content, str) else json.dumps(content),
                model=data.get("model") or model,
                usage=usage,
                latency_ms=latency,
                finish_reason=finish,
                attempts=attempts,
                status=response.status_code,
            )

        except httpx.TimeoutException:
            latency = int((time.perf_counter() - t0) * 1000)
            error = ProviderTimeoutError("Provider request timed out")
            db.record_usage(model, stage, False, None, latency, None, error.code)
            last_error = error
            if attempt == total_attempts - 1:
                raise error
            time.sleep(_backoff(attempt, None))
        except httpx.HTTPError as exc:
            latency = int((time.perf_counter() - t0) * 1000)
            error = ProviderUnavailableError(
                f"Provider unreachable: {_redact(type(exc).__name__)}"
            )
            db.record_usage(model, stage, False, None, latency, None, error.code)
            last_error = error
            if attempt == total_attempts - 1:
                raise error
            time.sleep(_backoff(attempt, None))
        except (KeyError, IndexError, TypeError, ValueError):
            latency = int((time.perf_counter() - t0) * 1000)
            error = ProviderSchemaError("Provider response did not match the chat schema")
            db.record_usage(model, stage, False, None, latency, None, error.code)
            last_error = error
            if attempt == total_attempts - 1:
                raise error
            time.sleep(_backoff(attempt, None))

    raise last_error or ProviderError("Provider call failed")


def chat_json(messages: list[dict], *, model: str, stage: str = "chat", **kwargs) -> tuple[dict, ChatResult]:
    """Chat, then strictly parse one JSON object out of the reply.

    A syntactically invalid reply is a *schema* failure, not a transport failure,
    so it is retried separately from :func:`chat`'s own HTTP-level retries.
    """
    from ..schema import parse_structured

    last: ProviderSchemaError | None = None
    budget = max(1, config.HAROUTER_MAX_RETRIES + 1)
    for attempt in range(budget):
        result = chat(messages, model=model, stage=stage, json_mode=True, **kwargs)
        try:
            parsed = parse_structured(result.content)
        except ValueError:
            last = ProviderSchemaError(
                "Provider returned text that did not contain a JSON object"
            )
            if attempt < budget - 1:
                time.sleep(_backoff(attempt, None))
            continue
        return parsed, result
    raise last or ProviderSchemaError("Provider returned unusable JSON")


def list_models(transport=None) -> dict:
    """``GET /models`` discovery. Never raises; returns a status envelope."""
    if not config.HAROUTER_KEY:
        return {"ok": False, "error": "not_configured", "models": []}
    try:
        kwargs = {"timeout": httpx.Timeout(20, connect=10)}
        if transport is not None:
            kwargs["transport"] = transport
        with _client(**kwargs) as client:
            response = client.get(
                config.HAROUTER_URL + "/models",
                headers={"Authorization": "Bearer " + config.HAROUTER_KEY},
            )
        if response.status_code >= 400:
            return {"ok": False, "error": f"HTTP {response.status_code}", "models": []}
        data = response.json()
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            items = data if isinstance(data, list) else []
        ids = []
        for item in items:
            if isinstance(item, dict):
                value = item.get("id") or item.get("name")
                if isinstance(value, str) and value:
                    ids.append(value)
            elif isinstance(item, str):
                ids.append(item)
        return {"ok": True, "models": sorted(set(ids)), "raw_count": len(ids)}
    except (httpx.HTTPError, ValueError, TypeError):
        return {"ok": False, "error": "unreachable", "models": []}


def health_check(transport=None) -> dict:
    """Cheap provider liveness probe used by /api/v1/system/health."""
    if not config.HAROUTER_KEY:
        return {"configured": False, "reachable": False, "state": "unconfigured",
                "detail": "HAROUTER_API_KEY is not set",
                "base_url": config.HAROUTER_URL}
    started = time.perf_counter()
    result = list_models(transport=transport)
    latency = int((time.perf_counter() - started) * 1000)
    if result.get("ok"):
        return {"configured": True, "reachable": True, "state": "ok",
                "latency_ms": latency, "model_count": len(result["models"]),
                "base_url": config.HAROUTER_URL}
    return {"configured": True, "reachable": False, "state": "error",
            "latency_ms": latency, "detail": result.get("error"),
            "base_url": config.HAROUTER_URL}


def model_registry():
    """Public, secret-free capability table for the UI."""
    return [
        {
            "id": name,
            "allowed": name in config.MODEL_ALLOWLIST,
            "default": name == config.DEFAULT_MODEL,
            **capabilities(name),
        }
        for name in config.MODEL_ALLOWLIST
    ]


def probe_capabilities(transport=None) -> dict:
    """Best-effort live evidence gathering.

    Sends one tiny chat request and records whether strict JSON was honoured.
    Deliberately never claims image/audio/video support.
    """
    if not config.HAROUTER_KEY:
        return {"ok": False, "error": "not_configured", "probed": []}
    probed = []
    for name in config.MODEL_ALLOWLIST:
        entry = {"model": name, "chat": False, "json": False, "error": None}
        try:
            result = chat(
                [
                    {"role": "system", "content": 'Reply with only the JSON object {"ok":true}.'},
                    {"role": "user", "content": "ping"},
                ],
                model=name,
                stage="probe",
                max_tokens=24,
                temperature=0,
                json_mode=True,
                transport=transport,
            )
            entry["chat"] = True
            entry["latency_ms"] = result.latency_ms
            try:
                from ..schema import parse_structured

                parse_structured(result.content)
                entry["json"] = True
            except ValueError:
                entry["json"] = False
        except ProviderError as exc:
            entry["error"] = exc.code
        probed.append(entry)
    return {"ok": True, "probed": probed, "native_video": False}
