"""Regression and security tests for Hau AI Video Studio.

Run with:  python -m unittest discover -s tests -v
Every test class owns a throwaway data directory; nothing touches ./data.
"""
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from studio import config, db, planner
from studio.api import app
from studio.errors import (
    CapabilityError,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderSchemaError,
    ProviderTimeoutError,
)
from studio.media import assets as asset_store
from studio.media import subtitles
from studio.pipeline import run as pipeline
from studio.providers import harouter
from studio.schema import (
    AssetRequirement,
    JobRequest,
    Plan,
    Scene,
    Source,
    Storyboard,
    StoryboardMeta,
    parse_structured,
)
from studio.worker import work_one

TOKEN = "test-token-" + "x" * 30
READ_TOKEN = "reader-token-" + "y" * 28


class Base(unittest.TestCase):
    """Shared fixture: isolated data dir, fresh app client."""

    extra_env: dict = {}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patches = [
            patch.object(db, "DATA", self.root),
            patch.object(config, "DATA", self.root),
            patch.object(config, "ARTIFACT_ROOT", self.root / "artifacts"),
            patch.object(config, "UPLOAD_ROOT", self.root / "assets"),
            patch.object(config, "API_TOKEN", TOKEN),
            patch.object(config, "READ_TOKEN", READ_TOKEN),
            patch.object(config, "HAROUTER_KEY", ""),
            patch.object(config, "ALLOW_UNAUTHENTICATED_LOCAL", False),
            patch.object(config, "AUDIT_LOG", True),
            patch.object(config, "ALLOW_REMOTE_ASSETS", False),
            patch.object(config, "RENDER_FPS", 24),
            patch.object(config, "CAPTION_MODE", "burn"),
            patch.object(config, "TRANSITION", "crossfade"),
        ]
        for key, value in self.extra_env.items():
            self.patches.append(patch.object(config, key, value))
        for item in self.patches:
            item.start()
        self.client = TestClient(app)
        self.client.__enter__()
        self.headers = {"Authorization": "Bearer " + TOKEN}

    def tearDown(self):
        self.client.__exit__(None, None, None)
        for item in self.patches[::-1]:
            item.stop()
        self.temp.cleanup()

    def submit(self, extra=None, idem=None):
        headers = dict(self.headers)
        if idem:
            headers["Idempotency-Key"] = idem
        payload = {"topic": "Test studio", "scenes": 2, **(extra or {})}
        return self.client.post("/api/v1/jobs", json=payload, headers=headers)

    def run_job(self, extra=None, idem=None):
        response = self.submit(extra, idem)
        self.assertEqual(response.status_code, 202, response.text)
        job_id = response.json()["id"]
        self.assertTrue(work_one())
        return job_id, db.get(job_id)


class AuthTests(Base):
    def test_health_is_public_and_scoped(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["scope"], "api only")

    def test_api_requires_bearer(self):
        self.assertEqual(self.client.get("/api/v1/jobs").status_code, 401)
        self.assertEqual(
            self.client.get("/api/v1/jobs", headers={"Authorization": "Bearer wrong"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/api/v1/jobs", headers={"Authorization": TOKEN}).status_code, 401
        )

    def test_read_token_is_read_only(self):
        reader = {"Authorization": "Bearer " + READ_TOKEN}
        self.assertEqual(self.client.get("/api/v1/jobs", headers=reader).status_code, 200)
        response = self.client.post(
            "/api/v1/jobs", json={"topic": "nope", "scenes": 2}, headers=reader
        )
        self.assertEqual(response.status_code, 403)

    def test_security_headers_present(self):
        response = self.client.get("/health")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])

    def test_oversized_body_rejected(self):
        response = self.client.post(
            "/api/v1/jobs",
            content=b"x" * (config.MAX_REQUEST_BYTES + 10),
            headers={**self.headers, "Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 413)


class ValidationTests(Base):
    def test_invalid_requests(self):
        self.assertEqual(self.submit({"scenes": 99}).status_code, 422)
        self.assertEqual(self.submit({"model": "not-allowed"}).status_code, 422)
        self.assertEqual(self.submit({"mode": "harouter"}).status_code, 409)
        self.assertEqual(self.submit({"aspect": "4:3"}).status_code, 422)
        self.assertEqual(self.submit({"topic": "x"}).status_code, 422)
        self.assertEqual(self.submit({"unknown": True}).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/jobs/not-a-uuid", headers=self.headers).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/jobs/" + str(uuid4()), headers=self.headers).status_code, 404)

    def test_topic_is_sanitised(self):
        response = self.submit({"topic": "Clean\u0000\u0007 text"})
        self.assertEqual(response.status_code, 202)
        self.assertNotIn("\u0000", response.json()["request"]["topic"])


class IdempotencyTests(Base):
    def test_same_key_returns_same_job(self):
        first = self.submit(idem="fixed")
        second = self.submit(idem="fixed")
        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(self.submit({"topic": "different"}, idem="fixed").status_code, 409)

    def test_different_keys_create_different_jobs(self):
        a = self.submit(idem="k1").json()["id"]
        b = self.submit(idem="k2").json()["id"]
        self.assertNotEqual(a, b)


class QueueTests(Base):
    def test_lease_expiry_and_attempt_isolation(self):
        job = self.submit().json()
        claimed = db.claim()
        self.assertEqual(claimed["id"], job["id"])
        self.assertEqual(claimed["attempt"], 1)
        with db.connect() as conn:
            conn.execute("UPDATE jobs SET lease=? WHERE id=?", (time.time() - 1, job["id"]))
        self.assertIsNone(db.claim())
        failed = db.get(job["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error_code"], "lease_expired")

        self.assertEqual(
            self.client.post(f"/api/v1/jobs/{job['id']}/retry", headers=self.headers).status_code, 202
        )
        next_job = db.claim()
        self.assertEqual(next_job["attempt"], 2)
        # A stale attempt must never be able to write terminal state.
        with self.assertRaises(Exception):
            db.update(job["id"], 1, "succeeded", 100, "complete")

    def test_stale_worker_rows_are_pruned(self):
        """A recreated worker must not leave a permanent ghost in the count."""
        db.worker_up("worker-live", "host", 111, None, "1.0.0-rc1")
        db.worker_up("worker-dead", "host", 222, None, "1.0.0-rc1")
        # Age one row beyond the staleness window, as a killed process would be.
        with db.connect() as conn:
            conn.execute(
                "UPDATE workers SET heartbeat=? WHERE id=?",
                (time.time() - config.WORKER_STALE_SECONDS - 5, "worker-dead"),
            )
        # The live worker's next heartbeat prunes the dead row.
        db.worker_up("worker-live", "host", 111, None, "1.0.0-rc1")
        rows = {row["id"]: row for row in db.workers()}
        self.assertIn("worker-live", rows)
        self.assertTrue(rows["worker-live"]["alive"])
        self.assertNotIn("worker-dead", rows)

    def test_worker_registers_before_claiming_any_job(self):
        """A freshly started worker must be visible immediately.

        It used to register only on the first job claim or after 30 idle polls
        (60 s at the default poll interval). A post-deploy health check within
        that window saw ``alive: 0`` and failed even though the worker was
        healthy.
        """
        from studio import worker as worker_module

        self.assertEqual(db.workers(), [])
        worker_module.register()
        rows = db.workers()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["alive"])
        self.assertIsNone(rows[0]["current_job"])
        # Idle registration must not consume a job.
        self.assertIsNone(db.claim())

    def test_cancel_queued_job(self):
        job = self.submit().json()
        response = self.client.post(f"/api/v1/jobs/{job['id']}/cancel", headers=self.headers)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(db.get(job["id"])["status"], "cancelled")
        self.assertIsNone(db.claim())

    def test_cancel_running_job_is_flagged(self):
        job = self.submit().json()
        db.claim()
        self.client.post(f"/api/v1/jobs/{job['id']}/cancel", headers=self.headers)
        self.assertTrue(db.cancel_requested(job["id"], 1))

    def test_retry_requires_failed(self):
        job = self.submit().json()
        response = self.client.post(f"/api/v1/jobs/{job['id']}/retry", headers=self.headers)
        self.assertEqual(response.status_code, 409)

    def test_queue_limit(self):
        with patch.object(config, "MAX_JOBS", 2):
            self.assertEqual(self.submit(idem="a").status_code, 202)
            self.assertEqual(self.submit(idem="b").status_code, 202)
            self.assertEqual(self.submit(idem="c").status_code, 429)


class StoryboardTests(Base):
    def test_demo_storyboard_is_deterministic(self):
        req = JobRequest(topic="A sample topic", scenes=3)
        first = planner.demo_plan(req)
        self.assertEqual(len(first.scenes), 3)
        self.assertEqual(first, planner.demo_plan(req))
        self.assertEqual(planner.parse_plan(first.model_dump_json(), 3), first)
        with self.assertRaises(ValueError):
            planner.parse_plan(first.model_dump_json(), 2)

    def test_strict_json_extraction(self):
        self.assertEqual(parse_structured('```json\n{"a":1}\n```'), {"a": 1})
        self.assertEqual(parse_structured('Sure: {"a": {"b": 2}} done'), {"a": {"b": 2}})
        with self.assertRaises(ValueError):
            parse_structured("no json here")

    def test_extra_fields_rejected(self):
        payload = {
            "meta": {"title": "t", "objective": "", "audience": "", "hook": "",
                     "tone": "neutral", "language": "en"},
            "scenes": [
                {"heading": "h", "body": "b", "narration": "n", "seconds": 4,
                 "evil": "rm -rf /"}
            ] * 2,
        }
        with self.assertRaises(Exception):
            Storyboard.model_validate(payload)

    def test_harouter_contract(self):
        req = JobRequest(topic="A sample topic", mode="harouter", scenes=2)
        expected = planner.demo_plan(req)

        def route(request):
            self.assertTrue(str(request.url).endswith("/chat/completions"))
            self.assertEqual(request.headers["authorization"], "Bearer fake-test-key")
            body = json.loads(request.content)
            self.assertEqual(body["model"], req.model)
            self.assertEqual(body["response_format"], {"type": "json_object"})
            return httpx.Response(
                200,
                json={
                    "model": req.model,
                    "choices": [{"message": {"content": expected.model_dump_json()},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
                },
            )

        mock = httpx.MockTransport(route)
        original = harouter._client

        def patched_client(**kwargs):
            kwargs["transport"] = mock
            return original(**kwargs)

        with patch.object(config, "HAROUTER_KEY", "fake-test-key"), patch.object(
            harouter, "_client", patched_client
        ):
            board = planner.generate_storyboard(req)
        self.assertEqual(len(board.scenes), 2)
        self.assertEqual(board.generator, "harouter")

    def test_invented_sources_are_stripped(self):
        supplied = [Source(label="Official docs", url="https://example.com/docs")]
        req = JobRequest(
            topic="Topic", mode="harouter", scenes=2, sources=supplied
        )
        payload = {
            "meta": {"title": "t", "objective": "", "audience": "", "hook": "",
                     "tone": "neutral", "language": "en"},
            "scenes": [
                {"heading": "h1", "body": "b", "narration": "n", "seconds": 4},
                {"heading": "h2", "body": "b", "narration": "n", "seconds": 4},
            ],
            "sources": [
                {"label": "Official docs", "url": "https://example.com/docs", "note": ""},
                {"label": "Made up study", "url": "https://fake.example/x", "note": ""},
            ],
        }
        board = planner._coerce_storyboard(payload, req, model="m")
        self.assertEqual(len(board.sources), 1)
        self.assertEqual(board.sources[0].label, "Official docs")

    def test_storyboard_api_lifecycle(self):
        response = self.client.post(
            "/api/v1/storyboards",
            json={"topic": "Editable board", "scenes": 2, "mode": "demo"},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 201)
        board = response.json()
        board_id = board["id"]
        self.assertEqual(board["version"], 1)
        self.assertEqual(board["status"], "draft")

        patched = self.client.patch(
            f"/api/v1/storyboards/{board_id}/scenes/0",
            json={"heading": "New heading", "seconds": 7},
            headers=self.headers,
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["version"], 2)
        self.assertEqual(patched.json()["storyboard"]["scenes"][0]["heading"], "New heading")
        self.assertEqual(patched.json()["storyboard"]["scenes"][0]["seconds"], 7)

        versions = self.client.get(
            f"/api/v1/storyboards/{board_id}/versions", headers=self.headers
        ).json()["versions"]
        self.assertEqual(len(versions), 2)

        approved = self.client.post(
            f"/api/v1/storyboards/{board_id}/approve", json={"approved": True},
            headers=self.headers,
        )
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "approved")

        bad = self.client.patch(
            f"/api/v1/storyboards/{board_id}/scenes/9",
            json={"heading": "x"}, headers=self.headers,
        )
        self.assertEqual(bad.status_code, 404)


class ProviderErrorTests(Base):
    def _call(self, response=None, exc=None):
        def route(request):
            if exc:
                raise exc
            return response

        with patch.object(config, "HAROUTER_KEY", "k"), patch.object(
            config, "HAROUTER_MAX_RETRIES", 0
        ):
            return harouter.chat(
                [{"role": "user", "content": "hi"}],
                model="deepseek-v4.1-flash-1214",
                transport=httpx.MockTransport(route),
            )

    def test_auth_error_not_retried(self):
        with self.assertRaises(ProviderAuthError):
            self._call(httpx.Response(401, text="bad key"))

    def test_rate_limit_retryable(self):
        with self.assertRaises(ProviderRateLimitError):
            self._call(httpx.Response(429, text="slow down"))

    def test_timeout_classified(self):
        with self.assertRaises(ProviderTimeoutError):
            self._call(exc=httpx.ReadTimeout("timeout"))

    def test_bad_payload_classified(self):
        with self.assertRaises(ProviderSchemaError):
            self._call(httpx.Response(200, json={"choices": []}))

    def test_capability_registry_never_claims_video(self):
        for entry in harouter.model_registry():
            self.assertFalse(entry["video"], entry)
            self.assertFalse(entry["image"], entry)

    def test_provider_body_is_redacted(self):
        with self.assertRaises(Exception) as ctx:
            self._call(httpx.Response(500, text="Authorization: Bearer sk-secret123456"))
        self.assertNotIn("sk-secret123456", str(ctx.exception))


class MediaValidationTests(Base):
    def _upload(self, data, filename="a.png", license="original", content_type="image/png"):
        return self.client.post(
            "/api/v1/assets",
            content=data,
            headers={
                **self.headers,
                "Content-Type": content_type,
                "X-Filename": filename,
                "X-License": license,
            },
        )

    def test_upload_requires_license(self):
        png = _tiny_png()
        response = self.client.post(
            "/api/v1/assets",
            content=png,
            headers={**self.headers, "Content-Type": "image/png", "X-Filename": "a.png"},
        )
        self.assertEqual(response.status_code, 422)

    def test_path_traversal_filename_is_neutralised(self):
        response = self._upload(_tiny_png(), filename="../../etc/passwd.png")
        self.assertEqual(response.status_code, 201, response.text)
        self.assertNotIn("..", response.json()["filename"])
        self.assertNotIn("/", response.json()["filename"])

    def test_disguised_executable_rejected(self):
        response = self._upload(b"MZ\x90\x00" + b"\x00" * 200, filename="evil.png")
        self.assertEqual(response.status_code, 422)

    def test_asset_crud(self):
        response = self._upload(_tiny_png(), license="CC0")
        self.assertEqual(response.status_code, 201, response.text)
        asset_id = response.json()["id"]
        listed = self.client.get("/api/v1/assets", headers=self.headers).json()
        self.assertEqual(len(listed["assets"]), 1)
        self.assertEqual(
            self.client.get(f"/api/v1/assets/{asset_id}/file", headers=self.headers).status_code, 200
        )
        self.assertEqual(
            self.client.delete(f"/api/v1/assets/{asset_id}", headers=self.headers).status_code, 204
        )
        self.assertEqual(
            self.client.get(f"/api/v1/assets/{asset_id}", headers=self.headers).status_code, 404
        )

    def test_remote_import_disabled_by_default(self):
        response = self.client.post(
            "/api/v1/assets/remote?url=https://example.com/a.png&license=CC0",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 409)

    def test_ssrf_host_blocked_even_when_enabled(self):
        with patch.object(config, "ALLOW_REMOTE_ASSETS", True), patch.object(
            config, "ASSET_HOST_ALLOWLIST", ("127.0.0.1",)
        ):
            with self.assertRaises(Exception):
                asset_store.check_host("http://127.0.0.1/secret")

    def test_asset_path_escape_refused(self):
        with self.assertRaises(Exception):
            asset_store.asset_path({"stored_name": "../escape.png"})


class RenderTests(Base):
    def test_portrait_720p_render(self):
        job_id, job = self.run_job({"language": "en"})
        self.assertEqual(job["status"], "succeeded", job.get("error"))
        qc = self.client.get(f"/api/v1/jobs/{job_id}/artifact/qc", headers=self.headers).json()
        self.assertEqual((qc["width"], qc["height"]), (720, 1280))
        self.assertEqual(qc["video_codec"], "h264")
        self.assertEqual(qc["audio_codec"], "aac")
        self.assertAlmostEqual(qc["duration"], 12, delta=1.5)
        self.assertTrue(qc["passed"])
        self.assertFalse(qc["native_generative_video"])
        video = self.client.get(f"/api/v1/jobs/{job_id}/artifact/video", headers=self.headers)
        self.assertEqual(video.status_code, 200)
        self.assertIn(b"ftyp", video.content[:100])
        self.assertEqual(
            self.client.get(f"/api/v1/jobs/{job_id}/artifact/video").status_code, 401
        )
        self.assertEqual(
            self.client.get(f"/api/v1/jobs/{job_id}/artifact/bad", headers=self.headers).status_code,
            404,
        )

    def test_landscape_1080p_render(self):
        job_id, job = self.run_job(
            {"aspect": "16:9", "resolution": "1080p", "scenes": 2, "language": "en"}
        )
        self.assertEqual(job["status"], "succeeded", job.get("error"))
        qc = self.client.get(f"/api/v1/jobs/{job_id}/artifact/qc", headers=self.headers).json()
        self.assertEqual((qc["width"], qc["height"]), (1920, 1080))

    def test_captions_are_emitted(self):
        job_id, _ = self.run_job({"language": "en"})
        srt = self.client.get(
            f"/api/v1/jobs/{job_id}/artifact/captions-srt", headers=self.headers
        )
        self.assertEqual(srt.status_code, 200)
        self.assertIn(b"-->", srt.content)
        vtt = self.client.get(
            f"/api/v1/jobs/{job_id}/artifact/captions-vtt", headers=self.headers
        )
        self.assertTrue(vtt.content.startswith(b"WEBVTT"))

    def test_artifact_listing(self):
        job_id, _ = self.run_job({"language": "en"})
        listing = self.client.get(
            f"/api/v1/jobs/{job_id}/artifacts", headers=self.headers
        ).json()
        kinds = {item["kind"] for item in listing["artifacts"]}
        self.assertTrue({"video", "plan", "qc", "captions-srt"} <= kinds)

    def test_render_before_completion_conflicts(self):
        job = self.submit().json()
        self.assertEqual(
            self.client.get(f"/api/v1/jobs/{job['id']}/artifact/video", headers=self.headers).status_code,
            409,
        )


class SubtitleTests(unittest.TestCase):
    def test_cues_cover_the_timeline(self):
        scenes = [
            {"narration": "First sentence. Second sentence here.", "seconds": 6,
             "start": 0, "duration": 6},
            {"narration": "A third scene.", "seconds": 4, "start": 6, "duration": 4},
        ]
        cues = subtitles.build_cues(scenes)
        self.assertGreaterEqual(len(cues), 3)
        self.assertEqual(cues[0].start, 0)
        self.assertLessEqual(cues[-1].end, 10.01)
        for cue in cues:
            self.assertLessEqual(len(cue.text), subtitles.MAX_CUE_CHARS)
            self.assertLessEqual(len(cue.lines()), subtitles.MAX_CUE_LINES)

    def test_srt_and_vtt_formatting(self):
        cues = subtitles.build_cues([{"narration": "Hello world.", "seconds": 3,
                                      "start": 0, "duration": 3}])
        srt = subtitles.to_srt(cues)
        self.assertTrue(srt.startswith("1\n00:00:00,000 --> "))
        self.assertIn("Hello world.", srt)
        self.assertTrue(subtitles.to_vtt(cues).startswith("WEBVTT"))

    def test_readability_report_flags_walls_of_text(self):
        cue = subtitles.Cue(1, 0.0, 1.2, "x" * 200, 0)
        report = subtitles.readability_report([cue])
        self.assertFalse(report["passed"])


class SystemTests(Base):
    def test_health_reports_components(self):
        with patch.object(config, "HAROUTER_KEY", "live-secret-value-123456"):
            response = self.client.get("/api/v1/system/health", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("worker", body)
        self.assertIn("storage", body)
        self.assertEqual(
            body["classification"]["native_generative_video"],
            "unavailable (no verified provider)",
        )
        self.assertNotIn("live-secret-value-123456", json.dumps(body))

    def test_config_never_leaks_secrets(self):
        with patch.object(config, "HAROUTER_KEY", "super-secret-key"):
            body = self.client.get("/api/v1/config", headers=self.headers).text
        self.assertNotIn("super-secret-key", body)

    def test_usage_and_audit(self):
        self.submit()
        usage = self.client.get("/api/v1/system/usage", headers=self.headers)
        self.assertEqual(usage.status_code, 200)
        audit = self.client.get("/api/v1/system/audit", headers=self.headers).json()
        self.assertTrue(any(item["action"] == "job.create" for item in audit["audit"]))

    def test_purge_dry_run(self):
        job_id, _ = self.run_job({"language": "en"})
        result = self.client.post("/api/v1/system/purge?days=1", headers=self.headers).json()
        self.assertTrue(result["dry_run"])
        self.assertTrue(Path(config.ARTIFACT_ROOT).exists())


class PipelineTests(unittest.TestCase):
    def test_stage_bands_are_monotonic(self):
        from studio.pipeline.stages import STAGES

        previous = 0
        for stage in STAGES:
            self.assertGreaterEqual(stage.start, previous)
            self.assertLessEqual(stage.start, stage.end)
            previous = stage.end
        self.assertEqual(previous, 100)


# --------------------------------------------------------------------------
# v1.0-FINAL additions: templates, cinematography, SSRF pinning, native video
# --------------------------------------------------------------------------
class TemplateTests(Base):
    def test_every_template_renders_a_real_mp4(self):
        """All seven templates must produce a QC-passing MP4, not a stub."""
        from studio import templates
        from studio.render import probe

        # One representative per template; cheap 720p to keep the suite fast.
        aspect_for = {
            "documentary": "16:9", "dataviz": "16:9", "cinematic": "16:9",
        }
        for key in templates.TEMPLATES:
            with self.subTest(template=key):
                job_id, job = self.run_job({
                    "template": key,
                    "aspect": aspect_for.get(key, "9:16"),
                    "scenes": 2,
                    "captions": "none",
                    "language": "en",
                }, idem=f"tpl-{key}")
                self.assertEqual(job["status"], "succeeded", job.get("error"))
                video = db.job_dir(job_id, job["attempt"]) / "video.mp4"
                self.assertTrue(video.is_file())
                meta = probe(video)
                stream = meta["streams"][0]
                self.assertEqual(stream["codec_name"], "h264")
                self.assertGreater(video.stat().st_size, 10_000)

    def test_templates_are_structurally_different(self):
        from studio import templates

        keys = list(templates.TEMPLATES)
        self.assertEqual(len(keys), 7)
        # Two templates must not share identical geometry and grade, or the
        # "different templates" claim would be cosmetic.
        signatures = {
            (t.title_scale, t.body_scale, t.letterbox, t.vignette, t.grain, t.reveal)
            for t in templates.TEMPLATES.values()
        }
        self.assertEqual(len(signatures), 7)

    def test_dataviz_template_draws_bars_from_scene_data(self):
        from studio import cinema, templates
        from studio.render import theme

        out = self.root / "bars.png"
        cinema.draw_bars(
            out,
            points=[{"label": "Alpha", "value": 10}, {"label": "Beta", "value": 80}],
            width=640, height=360, palette=theme("ocean"), title="Chart",
        )
        from PIL import Image

        self.assertTrue(out.is_file())
        with Image.open(out) as image:
            self.assertEqual(image.size, (640, 360))
            # Not a blank canvas: the bars and labels add non-background pixels.
            colours = image.convert("RGB").getcolors(maxcolors=100000)
            self.assertGreater(len(colours), 4)
        self.assertTrue(templates.get("dataviz").requires_data)

    def test_demo_topics_are_never_spliced_into_a_verb_phrase(self):
        """A topic must appear only as a standalone label.

        Splicing an arbitrary brief into a sentence frame produced output like
        "Meet Introducing the Atlas mechanical keyboard". The demo planner may
        only place the topic where a noun phrase is grammatically safe.
        """
        from studio import planner
        from studio.schema import JobRequest

        topic = "Introducing the Atlas mechanical keyboard"
        for template in ("explainer", "showcase", "technews", "documentary", "cinematic"):
            with self.subTest(template=template):
                board = planner._demo_storyboard(
                    JobRequest(topic=topic, language="en", scenes=3, template=template)
                )
                for scene in board.scenes:
                    for field in (scene.heading, scene.body, scene.narration):
                        lowered = field.lower()
                        # "meet introducing", "what introducing ... is" and similar
                        # splices are the failure mode; a bare topic is fine.
                        self.assertNotIn("meet introducing", lowered)
                        self.assertNotIn("what introducing", lowered)
                        self.assertNotIn("about introducing the atlas mechanical keyboard that", lowered)

    def test_high_crest_narration_is_normalised_not_attenuated(self):
        """A speech-shaped clip must be lifted to the target, not crushed.

        Single-pass ``loudnorm`` misbehaves on short, high-crest-factor audio:
        FFmpeg 5.1 measured this signal at about -22 LUFS with a peak at 0 dBTP
        and then attenuated it to roughly -34 dBFS, which failed the QC loudness
        gate on templates with short lines. Normalising with a padded
        measurement window fixes it.
        """
        import math
        import subprocess
        import wave

        from studio.media import tts

        workdir = self.root / "loudness"
        workdir.mkdir(parents=True, exist_ok=True)
        raw = workdir / "raw.wav"
        # Quiet harmonic bed plus short loud pulses: speech-like crest factor.
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i",
             "aevalsrc=0.9*lt(mod(t\\,0.35)\\,0.004)+0.06*sin(2*PI*220*t):s=22050:d=2.33",
             "-c:a", "pcm_s16le", str(raw)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        out = tts.normalize_audio(raw, workdir / "norm.wav")

        with wave.open(str(out)) as handle:
            data = handle.readframes(handle.getnframes())
            width = handle.getsampwidth()
            frames = handle.getnframes()
            rate = handle.getframerate()

        def rms_db(buffer: bytes, sampwidth: int) -> float:
            count = len(buffer) // sampwidth
            samples = [
                int.from_bytes(buffer[i * sampwidth:(i + 1) * sampwidth], "little", signed=True)
                for i in range(count)
            ]
            mean = sum(s * s for s in samples) / max(1, count)
            return 20 * math.log10(max(math.sqrt(mean), 1e-9) / (2 ** (8 * sampwidth - 1)))

        level = rms_db(data, width)
        # The old implementation produced about -34 dBFS for this input.
        self.assertGreater(level, -26.0, f"normalised clip is too quiet at {level:.1f} dBFS")
        self.assertLess(level, -9.0, f"normalised clip is too hot at {level:.1f} dBFS")
        # Duration must be preserved: padding is for measurement only.
        self.assertAlmostEqual(frames / rate, 2.33, delta=0.2)

    def test_burned_captions_do_not_double_print_the_body(self):
        """A card body is not drawn when burned captions already show the line.

        Previously the body and the subtitle repeated the same sentence in the
        same frame. With burned captions the subtitle carries the spoken line,
        so the card body must be suppressed.
        """
        from PIL import Image, ImageChops
        from studio import render, templates

        tpl = templates.get("cinematic")
        palette = {"bg": "#101014", "panel": "#17171F", "accent": "#F2A65A",
                   "fg": "#F5F5F7", "muted": "#9AA0AA", "caption_bg": "#0B0B0B", "caption_fg": "#FFFFFF"}
        base = dict(title="T", index=0, total=1, width=720, height=1280, aspect="9:16",
                    palette=palette, seed=1, show_caption=False, template=tpl)
        a = self.root / "card-with-body.png"
        b = self.root / "card-without-body.png"
        with_body = render.SceneRender(index=0, kind="card", seconds=6, heading="H",
                                       body="The spoken line, printed twice.", narration="The spoken line, printed twice.")
        without = render.SceneRender(index=0, kind="card", seconds=6, heading="H", body="",
                                     narration="The spoken line, printed twice.",
                                     extra={"suppress_body": True})
        render.render_card(a, scene=with_body, **base)
        render.render_card(b, scene=without, **base)
        diff = ImageChops.difference(Image.open(a).convert("RGB"), Image.open(b).convert("RGB"))
        self.assertIsNotNone(diff.getbbox(), "an empty body must still differ from a printed body")

        # With suppress_body the body is ignored even when the scene has one.
        c = self.root / "card-suppressed.png"
        suppressed = render.SceneRender(index=0, kind="card", seconds=6, heading="H",
                                        body="The spoken line, printed twice.",
                                        narration="The spoken line, printed twice.",
                                        extra={"suppress_body": True})
        render.render_card(c, scene=suppressed, **base)
        self.assertIsNone(
            ImageChops.difference(Image.open(b).convert("RGB"), Image.open(c).convert("RGB")).getbbox(),
            "suppress_body must hide the body on the rendered card",
        )

    def test_ass_wraps_exactly_like_srt_and_vtt(self):
        """Burned subtitle breaks must match the exported SRT/VTT breaks.

        ASS defaults to its own line breaking (``WrapStyle: 0``), which re-wrapped
        a two-line cue into three lines on screen and did not match the sidecars.
        ``WrapStyle: 2`` makes our breaks authoritative.
        """
        from studio.media import subtitles

        cue = subtitles.Cue(1, 0.0, 4.0, "Shown here the way you would actually use it.", 0)
        ass = subtitles.to_ass([cue], width=720, height=1280, theme={"caption_fg": "#FFFFFF"})
        self.assertIn("WrapStyle: 2", ass)
        self.assertIn(r"Shown here the way you\Nwould actually use it.", ass)
        # No orphan last word.
        self.assertEqual(len(cue.lines()), 2)
        self.assertGreater(len(cue.lines()[1].split()), 1)

    def test_both_mode_keeps_caption_panel_above_burned_subtitles(self):
        """``both`` mode must not print two caption systems in the same band.

        The card caption panel is a pixel block; burned subtitles occupy the
        bottom margin. Rendering the same scene with and without a reserve shows
        whether the panel respects the subtitle zone.
        """
        from PIL import Image
        from studio import render, templates

        tpl = templates.get("explainer")
        palette = {"bg": "#0E1720", "panel": "#13212C", "accent": "#7FD1E8",
                   "fg": "#F5F5F7", "muted": "#9AA0AA", "caption_bg": "#0B0B0B", "caption_fg": "#FFFFFF"}
        scene = render.SceneRender(index=0, kind="card", seconds=6, heading="How it works",
                                   body="", narration="Here is how it works.",
                                   on_screen_text="Here is how it works.")
        common = dict(title="T", index=0, total=1, width=720, height=1280, aspect="9:16",
                      palette=palette, seed=3, show_caption=True, template=tpl)

        free = self.root / "panel-free.png"
        reserved = self.root / "panel-reserved.png"
        render.render_card(free, scene=scene, reserve_bottom=0, **common)
        reserve = int(1280 * 0.14) + int(720 * 0.13)
        render.render_card(reserved, scene=scene, reserve_bottom=reserve, **common)

        def lowest_panel_row(path):
            """Bottom-most row that is a solid caption-panel colour."""
            image = Image.open(path).convert("RGB")
            bg = (11, 11, 11)
            last = 0
            for y in range(image.height):
                row = [image.getpixel((x, y)) for x in range(0, image.width, 24)]
                if sum(1 for px in row if px == bg) >= len(row) * 0.5:
                    last = y
            return last

        bottom = lowest_panel_row(reserved)
        self.assertLessEqual(bottom, 1280 - reserve + 8, "caption panel intrudes into the subtitle band")
        self.assertGreaterEqual(lowest_panel_row(free), bottom, "reserve must move the panel up")

    def test_grain_does_not_crush_the_image(self):
        from PIL import Image
        from studio import cinema
        flat = Image.new("RGB", (64, 64), (128, 128, 128))
        out = cinema.grain(flat, 0.26, seed=3)
        values = [p[0] for p in out.getdata()]
        mean = sum(values) / len(values)
        # The old implementation returned ~14 here; correct grain stays near 128.
        self.assertGreater(mean, 110)
        self.assertLess(mean, 146)

    def test_vignette_keeps_the_centre_untouched(self):
        from PIL import Image
        from studio import cinema

        bright = Image.new("RGB", (640, 360), (240, 240, 240))
        out = cinema.vignette(bright, 0.7)
        self.assertEqual(out.getpixel((320, 180)), (240, 240, 240))
        # The corner must darken.
        self.assertLess(out.getpixel((0, 0))[0], 240)

    def test_letterbox_adds_bars_without_cropping(self):
        from PIL import Image
        from studio import cinema

        frame = Image.new("RGB", (1920, 1080), (200, 100, 50))
        out = cinema.letterbox(frame, ratio=2.39)
        self.assertEqual(out.size, (1920, 1080))
        self.assertEqual(out.getpixel((960, 540)), (200, 100, 50))
        self.assertEqual(out.getpixel((960, 10)), (0, 0, 0))

    def test_cinematic_template_adds_intro_and_outro(self):
        from studio.render import probe

        job_id, job = self.run_job({
            "template": "cinematic", "aspect": "16:9", "scenes": 2,
            "captions": "none", "language": "en",
        }, idem="tpl-cinematic-cards")
        self.assertEqual(job["status"], "succeeded", job.get("error"))
        folder = db.job_dir(job_id, job["attempt"])
        meta = probe(folder / "video.mp4")
        duration = float(meta["format"]["duration"])
        # 2 scenes x 6s + 2.6 intro + 2.2 outro = 16.8s (minus transition overlap)
        self.assertGreater(duration, 14.0)
        qc = json.loads((folder / "qc.json").read_text())
        self.assertTrue(qc["intro_card"])
        self.assertTrue(qc["outro_card"])
        self.assertEqual(qc["template"]["key"], "cinematic")


class SsrfHardeningTests(Base):
    def test_private_resolution_is_refused_even_when_allowlisted(self):
        """S1: a name that resolves to a private address must not be fetched."""
        import socket

        from studio.errors import MediaError

        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 0))]
        with patch.object(config, "ALLOW_REMOTE_ASSETS", True), \
             patch.object(config, "ASSET_HOST_ALLOWLIST", ("cdn.example.com",)), \
             patch("socket.getaddrinfo", return_value=fake):
            with self.assertRaises(MediaError):
                asset_store.resolve_public("https://cdn.example.com/a.png")

    def test_link_local_resolution_is_refused(self):
        import socket

        from studio.errors import MediaError

        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 0))]
        with patch.object(config, "ASSET_HOST_ALLOWLIST", ("cdn.example.com",)), \
             patch("socket.getaddrinfo", return_value=fake):
            with self.assertRaises(MediaError):
                asset_store.resolve_public("https://cdn.example.com/latest/meta-data")

    def test_public_resolution_returns_pinned_ip(self):
        import socket

        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        with patch.object(config, "ASSET_HOST_ALLOWLIST", ("cdn.example.com",)), \
             patch("socket.getaddrinfo", return_value=fake):
            host, pinned = asset_store.resolve_public("https://cdn.example.com/a.png")
        self.assertEqual(host, "cdn.example.com")
        self.assertEqual(pinned, "93.184.216.34")

    def test_internal_suffixes_are_blocked(self):
        from studio.errors import MediaError

        with patch.object(config, "ASSET_HOST_ALLOWLIST", ("metadata.google.internal", "db.internal")):
            for url in ("http://metadata.google.internal/x", "http://db.internal/x"):
                with self.subTest(url=url):
                    with self.assertRaises(MediaError):
                        asset_store.check_host(url)

    def test_redirects_refused_when_disabled(self):
        from studio.errors import MediaError

        with patch.object(config, "ALLOW_REMOTE_ASSETS", True), \
             patch.object(config, "ASSET_HOST_ALLOWLIST", ("cdn.example.com",)), \
             patch.object(config, "ASSET_MAX_REDIRECTS", 0), \
             patch.object(asset_store, "resolve_public", return_value=("cdn.example.com", "93.184.216.34")):
            class FakeResponse:
                status_code = 302
                headers = {"location": "http://127.0.0.1/secret"}
                def close(self): pass
            class FakeClient:
                def __init__(self, **kw): pass
                def __enter__(self): return self
                def __exit__(self, *a): pass
                def build_request(self, *a, **kw): return object()
                def send(self, req, stream=True): return FakeResponse()
            with patch("httpx.Client", FakeClient):
                with self.assertRaises(MediaError):
                    asset_store.fetch_remote("https://cdn.example.com/a.png", license="test")

    def test_remote_import_still_disabled_by_default(self):
        from studio.errors import MediaError

        with patch.object(config, "ALLOW_REMOTE_ASSETS", False):
            with self.assertRaises(MediaError):
                asset_store.fetch_remote("https://cdn.example.com/a.png", license="test")


class NativeVideoTests(Base):
    def test_native_video_is_blocked_and_honest(self):
        status = self.client.get("/api/v1/native-video/status", headers=self.headers).json()
        self.assertFalse(status["available"])
        self.assertEqual(status["state"], "BLOCKED")
        self.assertFalse(status["core_requires_gpu"])
        self.assertTrue(all(not p["available"] for p in status["providers"]))

    def test_native_video_submission_is_refused(self):
        response = self.client.post(
            "/api/v1/native-video",
            json={"prompt": "a cinematic drone shot over a city at sunrise"},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 409)

    def test_gpu_detection_never_raises(self):
        from studio.providers import native

        info = native.gpu_status()
        self.assertIn("detected", info)
        self.assertIsInstance(info["detected"], bool)


class VoicePreviewTests(Base):
    def test_estimate_is_available(self):
        response = self.client.get(
            "/api/v1/voice/estimate?text=hello+world+test&language=en", headers=self.headers
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["words"], 3)
        self.assertGreater(body["estimated_seconds"], 0)

    def test_unknown_engine_reports_conflict(self):
        response = self.client.post(
            "/api/v1/voice/preview",
            json={"text": "hello", "language": "en", "engine": "not-installed"},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 409)

    def test_preview_returns_wav_when_an_engine_exists(self):
        from studio.media import tts

        if not any(p.available() for p in tts.PROVIDERS):
            self.skipTest("no local speech engine on this host")
        response = self.client.post(
            "/api/v1/voice/preview",
            json={"text": "Testing narration.", "language": "en"},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("audio/", response.headers["content-type"])
        self.assertGreater(len(response.content), 1000)
        self.assertIn("x-voice-engine", response.headers)

    def test_read_token_cannot_request_preview(self):
        reader = {"Authorization": "Bearer " + READ_TOKEN}
        response = self.client.post(
            "/api/v1/voice/preview", json={"text": "hi", "language": "en"}, headers=reader
        )
        self.assertEqual(response.status_code, 403)


class ArtifactPortabilityTests(Base):
    def test_artifact_resolution_uses_the_db_attempt_not_a_symlink(self):
        """The artifact path must come from the job row, so it works on Windows."""
        job_id, job = self.run_job({"captions": "none"}, idem="portable-1")
        self.assertEqual(job["status"], "succeeded")
        folder = db.job_dir(job_id, job["attempt"])
        self.assertTrue((folder / "video.mp4").is_file())
        # No symlink named "latest" is created anywhere under the artifact root.
        latest = db.job_dir(job_id, job["attempt"]).parent / "latest"
        self.assertFalse(latest.exists() and latest.is_symlink())
        listed = self.client.get(f"/api/v1/jobs/{job_id}/artifacts", headers=self.headers).json()
        self.assertTrue(any(item["kind"] == "video" for item in listed["artifacts"]))
        video = self.client.get(f"/api/v1/jobs/{job_id}/artifact/video", headers=self.headers)
        self.assertEqual(video.status_code, 200)
        self.assertGreater(len(video.content), 10_000)

    def test_retry_keeps_previous_attempt_directory(self):
        job_id, job = self.run_job({"captions": "none"}, idem="portable-retry")
        first_dir = db.job_dir(job_id, job["attempt"])
        self.assertTrue((first_dir / "video.mp4").is_file())
        # Force a terminal failure, retry, and confirm the first attempt's files
        # survive: a retry must never overwrite evidence of the previous run.
        with db.transaction() as conn:
            conn.execute(
                "UPDATE jobs SET status='failed', lease=NULL WHERE id=?", (job_id,)
            )
        retried = db.retry(job_id)
        self.assertIsNotNone(retried)
        self.assertEqual(retried["status"], "queued")
        second = db.claim()
        self.assertIsNotNone(second)
        self.assertEqual(second["attempt"], job["attempt"] + 1)
        self.assertTrue(first_dir.is_dir())
        self.assertTrue((first_dir / "video.mp4").is_file())


def _tiny_png() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (20, 30, 40)).save(buffer, "PNG")
    return buffer.getvalue()


if __name__ == "__main__":
    unittest.main()
