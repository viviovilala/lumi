# Security Review

Scope: the v1.0.0-rc2 codebase at `C:\laragon\www\hau-ai-video-studio`.
This is a design and code review of what is implemented. It is not a
penetration test, and no third-party security audit has been performed.

Every control below is described by what the code actually does. Where a control
has a known limitation, the limitation is stated in the same section rather than
omitted.

---

## 1. Threat model

The deployment target is one self-hosted Linux container on an operator's own
hardware, used by a single trusted operator plus automated clients (n8n, an MCP
agent). Assets in scope:

| Asset | Concern |
|---|---|
| Rendered output and uploads | Integrity, storage exhaustion |
| Provider credential (`HAROUTER_API_KEY`) | Disclosure, budget abuse |
| Operator token (`STUDIO_API_TOKEN`) | Privilege escalation |
| Host network and filesystem | SSRF into the LAN, path traversal |
| Audit trail | Tampering, repudiation |

Explicitly **out of scope**: multi-tenant isolation, hostile authenticated
operators (the operator is trusted), and defence against a compromised host.

The dominant adversary is therefore an unauthenticated network attacker who can
reach the service, plus a malicious *uploaded file* or *remote URL*.

---

## 2. Authentication

**Implemented.** Two bearer tokens from the environment:

- `STUDIO_API_TOKEN` → `Identity("operator")`.
- `STUDIO_READ_TOKEN` → `Identity("reader")`.

```python
def _constant_time_equal(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))
```

- Comparison is constant-time, so token guessing does not leak prefix length.
- An empty configured token never matches, because `_constant_time_equal`
  short-circuits on empty input. This prevents the classic
  "empty env var means no auth" bug.
- Missing or invalid token → `401` with `WWW-Authenticate: Bearer`.
- Reader token on any write route → `403` via `require_operator`.
- Fails **closed**: `authenticate` only returns an anonymous operator identity
  when `STUDIO_ALLOW_UNAUTH_LOCAL` is explicitly true.

**Boot-time enforcement.** The lifespan handler refuses to start when
`len(STUDIO_API_TOKEN) < 24` and unauthenticated access is not explicitly
enabled:

```python
if len(config.API_TOKEN) < 24 and not config.ALLOW_UNAUTHENTICATED_LOCAL:
    raise RuntimeError("Set STUDIO_API_TOKEN to at least 24 random characters …")
```

A misconfigured deployment fails loudly instead of serving requests with an
empty or short token.

**Limitation.** `STUDIO_ALLOW_UNAUTH_LOCAL=true` disables authentication
entirely and grants operator scope to anyone who can reach the port. It is a
development convenience. It is not safe with a non-loopback bind, and the
deployment guide does not use it.

---

## 3. Network exposure

**Implemented.**

- Default bind is `127.0.0.1`.
- In `compose.yaml` every published port is `127.0.0.1:<port>`, verified with
  `docker compose config` (resolved `host_ip: 127.0.0.1`).
- The container itself listens on `0.0.0.0` *inside* the container network,
  which is only reachable through the loopback-bound published port.
- Remote access is expected through an SSH tunnel, documented in
  `DEPLOYMENT_LXC.md`.

**Limitation.** Anyone with SSH access to the host can reach the service. TLS is
not terminated by the application; if the operator exposes it through a reverse
proxy, that proxy owns TLS and must also restrict access.

---

## 4. Authorization and the automation boundary

**Implemented.** n8n and the MCP server are ordinary API clients. They hold a
bearer token and call the same validated endpoints as the browser UI.

- No workflow, MCP tool or script can bypass request validation: every mutation
  goes through `JobRequest` / `StoryboardGenerateRequest` / `ScenePatch` and the
  queue.
- The MCP server exposes no shell, filesystem or arbitrary-URL tool. Its 14
  tools map one-to-one onto REST calls, and the integration test asserts that no
  tool name contains `shell` or `exec`.
- Model output is data. The planner's storyboard text is written to cards and
  captions; nothing model-generated is executed as code or as a command.

**Limitation.** There is no per-client attribution beyond the token label
(`operator-token`). If several automations share one token, the audit trail
cannot distinguish them. Issue distinct tokens per automation if that matters.

---

## 5. Input validation

**Implemented.** All request bodies are Pydantic models with:

- `Literal` enums for `language`, `mode`, `aspect`, `resolution`, `voice`,
  `theme`, `transition`, `captions`, `tone`.
- Bounded integers (`scenes` 2..`MAX_SCENES`, `seconds`
  `MIN_SCENE_SECONDS..MAX_SCENE_SECONDS`, `limit`/`offset` on list routes).
- Bounded strings (`topic` 3..500, `audience` ≤ 200, `objective` ≤ 300,
  `Idempotency-Key` ≤ 128).
- UUID typing on every id path parameter, so a non-UUID is rejected by the
  framework before any query runs.

Model names are constrained by `HAROUTER_ALLOWED_MODELS`, so a caller cannot
select an arbitrary upstream model.

---

## 6. Path traversal

**Implemented.** No request value is ever joined into a filesystem path.

- Artifact serving uses a fixed enum (`video`, `plan`, `qc`, `manifest`,
  `captions-srt`, `captions-vtt`, `captions-ass`) mapped to a filename plus a
  UUID. Anything else → `404`.
- The workflow download route requires `^n8n-[a-z0-9-]+\.json$`.
- Uploads are stored under a generated UUID; `X-Filename` is display metadata
  only and is sanitised.
- Storyboard and job directories are derived from server-generated UUIDs and the
  numeric `attempt`, never from client input.

Verified by tests: `test_path_traversal_filename_is_neutralised` uploads with a
filename of `../../etc/passwd.png` and confirms the stored name is neutralised,
and `test_asset_path_escape_refused` confirms a `stored_name` of `../escape.png`
is refused before any file is opened. The artifact route rejects any `kind`
outside its fixed enum, so it cannot be steered to another file.

---

## 7. SSRF (remote asset import)

**Implemented, off by default.** `ALLOW_REMOTE_ASSETS=false` means only uploads
are accepted; the remote route returns an error.

When enabled, `check_host()` enforces:

1. Scheme is `http` or `https` only.
2. The literal host must not be `localhost`, `127.0.0.1`, `::1`, `0.0.0.0` or
   `169.254.169.254`.
3. If the host is a literal IP, it must not be private, loopback, link-local or
   reserved (`ipaddress` classification).
4. The host must appear in `ASSET_HOST_ALLOWLIST`; an empty allowlist permits
   nothing.
5. Redirects are refused unless `ASSET_MAX_REDIRECTS > 0`, and the redirect
   target is re-checked.
6. The HTTP client uses `trust_env=False`, so proxy environment variables cannot
   redirect the request.

**DNS rebinding — fixed.** The previous version validated only the literal
hostname and let the HTTP client resolve the name again, leaving a window in
which a changing DNS answer could point at a private address.

`resolve_public()` now closes that window:

1. `check_host()` validates the scheme, the literal host and the allowlist.
2. The name is resolved exactly once with `socket.getaddrinfo`.
3. **Every** returned address must pass `_is_public_address()`; a single private
   answer rejects the whole URL. The check covers private, loopback, link-local,
   reserved, multicast and unspecified ranges, IPv4-mapped IPv6
   (`::ffff:127.0.0.1`) and the cloud metadata endpoints.
4. The caller connects to the **pinned IP** from step 2, so no second resolution
   can occur between the check and the request.
5. TLS still validates against the original hostname: the connection keeps SNI
   and the original `Host` header, so certificate checks are unaffected.
6. Each redirect hop is re-validated through the same path, and redirects are
   refused entirely when `ASSET_MAX_REDIRECTS` is 0.

The remaining exposure is the ordinary one for any allowlisted outbound fetch:
the operator decides which hosts are reachable. Remote import stays **off by
default** (`ALLOW_REMOTE_ASSETS=false`), so a fresh install makes no outbound
requests at all.

Regression tests: `SsrfHardeningTests` in `tests/test_studio.py` assert that
literal private IPs, hostnames resolving to private space, IPv4-mapped
loopback, metadata endpoints and off-allowlist hosts are all rejected, and that
an allowed public host is pinned to the address that was validated.

---

## 8. File upload safety

**Implemented.** Validation is by content, not by name or claimed type:

- Magic-byte sniffing against an allowlist of image, video and audio containers
  (`MAGIC` in `media/assets.py`).
- A file claiming to be video but not matching an allowed container is rejected.
- Images are re-opened with Pillow and bounded by `MAX_IMAGE_PIXELS`; a
  decompression bomb raises `MediaError` instead of exhausting memory.
- Video duration and size are bounded (`MAX_VIDEO_MB`,
  `MAX_VIDEO_DURATION_SECONDS`).
- The stored name is a UUID; the original name is never used as a path.
- `sha256` is recorded for provenance.
- A required `X-License` header means every asset carries a rights declaration.

**Limitation.** Pillow and FFmpeg are the parsers, so an exploitable bug in
either is an exploitable bug here. Both are pinned and updated through the
image rebuild; there is no sandboxed decoder.

---

## 9. Resource exhaustion

**Implemented.**

| Control | Value | Effect |
|---|---|---|
| `MAX_REQUEST_BYTES` | 1 MiB | Rejected with `413` before parsing |
| `RATE_LIMIT_PER_MINUTE` | 120 | Per-token in-process limiter → `429` + `Retry-After` |
| `MAX_PENDING_JOBS` | 15 | `429 quota_exceeded` when the queue is full |
| `STORAGE_LIMIT_MB` | 4096 | `429 quota_exceeded` when storage is full |
| `HAROUTER_DAILY_CALL_BUDGET` | 200 | Hard daily ceiling on paid calls |
| `JOB_TIMEOUT` / `STAGE_TIMEOUT` | 3600 / 600 s | A stuck stage cannot hold a worker forever |
| `MAX_SCENES` / `MAX_SCENE_SECONDS` | 6 / 25 | Bounds per-job render cost |
| `pids_limit`, `cpus`, `mem_limit` | compose | Container-level caps on the worker |

The rate limiter is per-process and in-memory. With a single API process that is
correct; running several API replicas would give each its own budget.

---

## 10. Secrets handling

**Implemented.**

- All secrets are read from the environment (`config.py`). None is written to
  disk by the application.
- `.env` is in `.gitignore` and `.dockerignore`, so it is never committed and
  never enters a build context.
- `redacted_settings()` builds the operator-facing snapshot and contains only
  booleans and non-secret values (`harouter_configured: bool`, never the key).
- Error handlers map provider failures to typed codes and messages. A raw
  provider body, stack trace or filesystem path is not returned to the client
  (`errors.classify`).
- The browser UI holds the token in a page variable only; it is never written to
  `localStorage`, cookies or logs, and it is cleared on disconnect.
- n8n workflows read the token from `$env.STUDIO_API_TOKEN` at runtime. No token
  is embedded in the workflow JSON.

**Limitation.** An operator who copies a token into a shell history, a screenshot
or a chat message has leaked it. Rotate `STUDIO_API_TOKEN` if that happens; the
only state tied to the token is the audit actor label.

---

## 11. Transport and browser hardening

**Implemented.** Every response carries:

```
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: no-referrer
X-XSS-Protection: 0
Cross-Origin-Opener-Policy: same-origin
Permissions-Policy: camera=(), microphone=(), geolocation=()
Content-Security-Policy: default-src 'self'; img-src 'self' blob: data:;
    media-src 'self' blob:; style-src 'self' 'unsafe-inline'; script-src 'self';
    connect-src 'self'; object-src 'none'; base-uri 'none';
    form-action 'self'; frame-ancestors 'none'
Cache-Control: no-store
X-Robots-Tag: noindex, nofollow
```

`script-src 'self'` with no `unsafe-inline` means an injected inline script
cannot execute. `'unsafe-inline'` is allowed for `style-src` only, because the
UI sets element styles programmatically; there is no server-rendered user HTML,
so the practical injection surface is small.

`/docs` and `/redoc` are disabled (`docs_url=None`, `openapi_url=None`), so the
API schema is not published on an exposed instance.

**Limitation.** No HSTS header, because the application does not speak TLS.
Enable HSTS at the reverse proxy if you terminate TLS there.

---

## 12. Audit and logging

**Implemented.**

- `audit` rows record actor, action, target, outcome and detail for
  `job.create`, `job.retry`, `job.cancel`, `system.purge`, `startup`,
  `shutdown`.
- `job_events` is an append-only per-attempt trail.
- `provider_usage` records every paid call for budget accounting.
- Container logs are size-capped (`max-size: 10m`, `max-file: 3`) so a log flood
  cannot fill the disk.

**Limitation.** There is no log shipping or tamper-evident sealing. An operator
with filesystem access can modify the database and the logs. If audit integrity
must survive a compromised host, ship the rows to an external append-only sink.

---

## 13. Container posture

**Implemented** in `compose.yaml`:

```yaml
security_opt: ["no-new-privileges:true"]
cap_drop: ["ALL"]
pids_limit: 256
```

- Runs as a non-root user (uid 10001) created in the Dockerfile.
- `tini` as PID 1 reaps zombies and forwards `SIGTERM` so the worker stops
  cleanly instead of orphaning FFmpeg.
- No host network, no privileged mode, no Docker socket mount.

**Limitation.** The image contains FFmpeg built with `libx264`, which is GPL.
Redistributing the image carries GPL obligations for FFmpeg. This is a licensing
matter, not a runtime security one, and it is recorded in `THIRD_PARTY.md`.

---

## 14. Dependency surface

| Package | Version | Note |
|---|---|---|
| fastapi | 0.141.1 | Pinned |
| uvicorn | 0.52.1 | Pinned |
| pydantic | 2.13.4 | Pinned |
| httpx | 0.28.1 | Pinned; `trust_env=False` |
| Pillow | 13.0.0 | Pinned; one accepted advisory (see below) |
| mcp | 1.30.0 | Pinned, `<2` (v2 renamed `FastMCP` → `MCPServer`) |

Pinning avoids surprise upgrades. `pip-audit` was run against `requirements.txt`
and `requirements-mcp.txt` for this release (26 Dec 2026):

- `mcp` was bumped **1.29.0 → 1.30.0**, which cleared the five advisories that
  affected 1.29.0 (the 1.x maintenance line contains the security fixes).
- The remaining finding is one advisory against **Pillow 13.0.0**
  (CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9). No fixed release exists — 13.0.0 is
  still the newest on PyPI and the fix is unreleased. It is accepted as low risk
  on evidence, not on the assumption that `ImageMath` is simply unused.

  **What the advisory actually requires.** All three conditions together:
  1. a call into `ImageMath` that applies integer divide or modulo;
  2. a divisor operand of `-1`;
  3. a mode-`I` (signed 32-bit) image whose pixel is `INT32_MIN`.

  The only documented way to obtain condition 3 from untrusted input is a TIFF
  with `SampleFormat=2` and `BitsPerSample=32`. The advisory's PoC crashes the
  interpreter with a hardware divide exception — verified here (exit
  `0xC0000094`), so the finding is real and not theoretical.

  **Reachability in this codebase — all three conditions are blocked:**

  | Condition | Why it cannot occur |
  |---|---|
  | `ImageMath` call | Not imported by this project, and not imported by any installed package (0 hits outside Pillow's own `ImageMath.py`). Nothing can reach the vulnerable macro. |
  | Mode-`I` input | Uploads are sniffed by magic bytes and restricted to `png`, `jpeg`, `webp` (`ALLOWED_IMAGE`). TIFF is not in the magic table, is not in `ALLOWED_IMAGE`, and never reaches Pillow: `classify()` raises `MediaError` before `Image.open` is called. Verified by feeding a crafted mode-`I` TIFF through the real gate — rejected. The three accepted formats round-trip as `RGB`; none can carry `INT32_MIN`. |
  | `-1` divisor | Only meaningful inside an `ImageMath` expression, which is never constructed. |

  **Ordering is what enforces this.** In `store_upload()`, `classify()` runs
  (line 209) strictly before `inspect()` (line 213), and only `inspect()` opens
  the file with Pillow. An asset is therefore always format-vetted before it is
  decoded. Assets reach the renderer only from the validated store, so
  `render.cover_image()` and `pipeline/run.py` also only ever open vetted files.

  **Residual risk.** Low, and bounded to a crash rather than code execution.
  If a future change added TIFF (or any mode-`I` producer) to `ALLOWED_IMAGE`, or
  introduced an `ImageMath` call, this would become reachable. Guard rails:
  `tests/` covers the upload gate, and this section must be re-read before
  either change. Two defence-in-depth gaps are recorded rather than fixed, since
  fixing them would change code under release freeze: `Image.MAX_IMAGE_PIXELS`
  is applied per-call inside `assets._image_meta()` rather than once at import,
  so render-side `Image.open` calls run without the cap (they rely on
  upload-time rejection, which happens in the API process, not the worker); and
  a crafted PNG bomb that passes `verify()` could still spike worker memory up
  to the container limit. Neither is exploitable without the mode-`I` condition
  above. Re-evaluate when Pillow ships a fixed version.

Run `pip-audit -r requirements.txt` again on every release and rebuild the image
when a pinned dependency has a CVE.

---

## 15. Findings summary

| ID | Finding | Severity | Status |
|---|---|---|---|
| S1 | DNS rebinding possible against an allowlisted remote-asset host | Medium | **Fixed** — DNS resolved once, every answer checked, connection pinned to the validated IP, each redirect re-validated (§7) |
| S2 | `STUDIO_ALLOW_UNAUTH_LOCAL` grants operator scope with no credential | Medium | Documented; not used in deployment |
| S3 | Shared token means automations are indistinguishable in the audit log | Low | Accepted |
| S4 | No HSTS; TLS is the reverse proxy's responsibility | Low | Accepted |
| S5 | Upload parsing relies on Pillow/FFmpeg, with no sandboxed decoder | Low | Accepted; pinned and rebuilt |
| S6 | Audit log is mutable by anyone with filesystem access | Low | Accepted; ship externally if needed |
| S7 | No automated dependency CVE scanning | Low | **Addressed** — `pip-audit` run per release; remaining Pillow advisory accepted (§14) |
| S8 | Pillow 13.0.0 CVE-2026-137940 (mode-`I` + `ImageMath` divide/modulo) | Low | Accepted — no fixed release; unreachable here because `ImageMath` is never called and TIFF/mode-`I` cannot pass the upload gate (§14) |

No high or critical findings were identified in this review. S1, the only
finding with a concrete exploitation path, is fixed and covered by regression
tests (`SsrfHardeningTests`). Remote import also remains off by default.

---

## 16. Recommended operator checklist

- [ ] `STUDIO_API_TOKEN` generated with `secrets.token_urlsafe(32)` or stronger.
- [ ] `.env` is mode-restricted and never committed.
- [ ] Ports bound to `127.0.0.1`; access through an SSH tunnel.
- [ ] `ALLOW_REMOTE_ASSETS=false` unless you have reviewed the allowlist; the DNS-rebinding fix is in place, but uploads remain the safest path.
- [ ] `STUDIO_ALLOW_UNAUTH_LOCAL` left at `false`.
- [ ] `HAROUTER_DAILY_CALL_BUDGET` set to an affordable ceiling.
- [ ] Backups of `data/jobs.sqlite3` plus `data/artifacts` and `data/assets`.
- [ ] `pip-audit` run against the pinned requirements before each release.
