"""Exercise token boundaries without external traffic or actual vehicle calls."""
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services import place_audio, place_context, public_search, router_engine, trip_planner
from app.services.errors import ServiceError


class TextRoutingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests = []
        real_client = httpx.AsyncClient

        def respond(req):
            self.requests.append(req)
            if req.url.path.endswith("/audio/transcriptions"):
                return httpx.Response(200, json={"text": "上吴村"})
            return httpx.Response(401, json={"error": "untrusted error"})

        for guard in (
            patch.dict(os.environ, {
                "OPENAI_BASE_URL": "https://api.openai.com/v1",
                "OPENAI_API_KEY": "official-test",
                "TEXT_BASE_URL": "https://text.example:9095/v1/",
                "TEXT_API_KEY": "text-test",
                "ROUTER_MODEL": "gpt-6.2-astra",
            }, clear=True),
            patch.object(httpx, "AsyncClient", side_effect=lambda **kw: real_client(
                transport=httpx.MockTransport(respond), **kw)),
            patch.object(router_engine.log_bus, "emit", AsyncMock()),
            patch.object(router_engine.log_bus, "record_usage"),
            patch.object(router_engine, "_execute", AsyncMock(side_effect=AssertionError("vehicle command"))),
        ):
            guard.start()
            self.addCleanup(guard.stop)

    async def test_text_failures_never_retry_on_audio_account(self):
        self.assertIsNone(await place_context._extract([], "去上吴村", ""))
        with self.assertRaises(ServiceError):
            await trip_planner._choose("选店", {"options": [{}]})
        result = await router_engine.dispatch_category("energy", "查询能源产品", model_only=True)
        self.assertFalse(result["ok"])
        with self.assertRaises(ServiceError):
            await public_search.search_web("公开资料")
        router_engine._execute.assert_not_awaited()
        self.assertEqual([req.url.path for req in self.requests],
                         ["/v1/chat/completions"] * 3 + ["/v1/responses"])
        rows = [call.args[1] for call in router_engine.log_bus.record_usage.call_args_list]
        self.assertEqual([row["purpose"] for row in rows],
                         ["place_extract", "trip_followup", "router_energy", "web_search"])
        for req, row in zip(self.requests, rows):
            self.assertEqual((req.url.scheme, req.url.host, req.url.port), ("https", "text.example", 9095))
            self.assertEqual(req.headers["authorization"], "Bearer text-test")
            self.assertEqual(json.loads(req.content)["model"], "gpt-6.2-astra")
            self.assertNotIn(b"official-test", req.content)
            self.assertEqual((row["model"], row["status"], row["http_status"]), ("gpt-6.2-astra", "failed", 401))
            self.assertNotIn("text-test", str(row))

    async def test_transcription_still_uses_official_account(self):
        clip = place_audio.current_clip.set(b"\x01\x00" * 480)
        try:
            self.assertEqual(await place_audio.recheck([]), "上吴村")
        finally:
            place_audio.current_clip.reset(clip)
        req, = self.requests
        self.assertEqual(str(req.url), "https://api.openai.com/v1/audio/transcriptions")
        self.assertEqual(req.headers["authorization"], "Bearer official-test")
        self.assertIn(b"gpt-transcribe", req.content)
        self.assertNotIn(b"text-test", req.content)


class TextConfigurationTests(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from app.core import config

        self.config = config
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / ".env"
        for guard in (patch.object(config, "ENV_PATH", self.path), patch.dict(os.environ, {}, clear=True)):
            guard.start()
            self.addCleanup(guard.stop)
        self.voice = {
            "OPENAI_BASE_URL": "https://api.openai.com/v1",
            "OPENAI_API_KEY": "official-test",
            "LIVE_MODEL": "gpt-live-1.1",
            "LIVE_VOICE": "voice-test",
        }
        self.text = {
            "TEXT_BASE_URL": "https://text.example:9095/v1/",
            "TEXT_API_KEY": "text-test",
            "ROUTER_MODEL": "gpt-6.2-astra",
            "LIVE_BACKEND_MODEL": "gpt-6.2-astra",
        }
        config.update_env(self.voice)

    def assert_rejected(self, updates, error=ValueError):
        before = self.path.read_bytes(), dict(os.environ)
        with self.assertRaises(error):
            self.config.update_env(updates)
        self.assertEqual((self.path.read_bytes(), dict(os.environ)), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_partial_external_config_never_borrows_voice_credentials(self):
        self.assertIsNone(self.config.live_text_backend())
        self.assertEqual(self.config.text_settings(),
                         ("https://api.openai.com/v1", "official-test", "gpt-4.1-mini"))
        for field in ("TEXT_BASE_URL", "TEXT_API_KEY"):
            partial = {field: self.text[field]}
            with self.subTest(field=field):
                self.assert_rejected(partial)
                with patch.dict(os.environ, partial):
                    for getter in (self.config.text_settings, self.config.live_text_backend):
                        with self.assertRaises(ValueError):
                            getter()

    def test_text_settings_and_masked_config_are_independent_of_voice(self):
        self.config.update_env(self.text)
        expected = ("https://text.example:9095/v1", "text-test", "gpt-6.2-astra")
        self.assertEqual(self.config.text_settings(), expected)
        self.assertEqual(self.config.live_text_backend(), expected)
        self.assertEqual(self.config.dotenv_values(self.path, interpolate=False), {**self.voice, **self.text})
        masked = self.config.get_masked_config()
        for field, value in {**self.voice, **self.text}.items():
            self.assertEqual(self.config.get_setting(field), value)
            if field.endswith("_API_KEY"):
                self.assertEqual(masked[field], {"configured": True, "value": "", "masked": "••••••"})
                self.assertNotIn(value, str(masked))
            else:
                self.assertEqual(masked[field]["value"], value)
        self.config.update_env({"LIVE_BACKEND_MODEL": "delegation-test", "OPENAI_API_KEY": "voice-rotated"})
        self.assertEqual(self.config.live_text_backend(), (*expected[:2], "delegation-test"))
        self.assertEqual(self.config.text_settings(), expected)

    def test_changing_endpoint_requires_resubmitting_key(self):
        self.config.update_env(self.text)
        new_base = "https://other.example/v1"
        self.assert_rejected({"TEXT_BASE_URL": new_base, "TEXT_API_KEY": " ", "ROUTER_MODEL": "unsaved"})
        self.config.update_env({"TEXT_BASE_URL": new_base, "TEXT_API_KEY": "new-text-test"})
        self.assertEqual(self.config.text_settings(), (new_base, "new-text-test", "gpt-6.2-astra"))
        self.assertEqual(self.config.get_setting("OPENAI_API_KEY"), self.voice["OPENAI_API_KEY"])
        saved = self.config.dotenv_values(self.path, interpolate=False)
        self.assertEqual((saved["TEXT_BASE_URL"], saved["TEXT_API_KEY"]), (new_base, "new-text-test"))

    def test_invalid_endpoint_and_failed_replace_preserve_file_and_process(self):
        self.assert_rejected({**self.text, "TEXT_BASE_URL": "http://text.example/v1"})
        with patch.object(self.config.os, "replace", side_effect=OSError("disk failure")):
            self.assert_rejected(self.text, OSError)
