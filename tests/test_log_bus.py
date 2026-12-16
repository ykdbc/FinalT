"""Durability and protocol checks; no external APIs or vehicle commands run."""
from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from app.core import log_bus as log_module
from app.core.log_bus import LogBus, redact
from app.services import router_engine, tesla_fleet, voice_actions
from app.services.errors import ServiceError


class FakeWebSocket:
    def __init__(self, fail=False):
        self.accepted = False
        self.entries = []
        self.fail = fail

    async def accept(self):
        self.accepted = True

    async def send_json(self, entry):
        if self.fail:
            raise RuntimeError("client disconnected")
        self.entries.append(entry.copy())


class LogBusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "logs"
        self.stderr = io.StringIO()
        stream_patch = patch("sys.stderr", self.stderr)
        stream_patch.start()
        self.addCleanup(stream_patch.stop)
        env_patch = patch.dict(os.environ, {"OPENAI_API_KEY": "configured-openai-secret"}, clear=True)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.bus = LogBus(log_dir=self.directory)
        self.addCleanup(self.bus.close)

    def read_events(self, path=None):
        return [json.loads(line) for line in (path or self.directory / "events.log").read_text().splitlines()]

    async def test_real_router_success_and_failure_are_persisted_before_restart(self):
        # Run the actual deterministic dispatcher and logging path. Only Fleet
        # execution is mocked; no model request or real climate action occurs.
        with patch.object(router_engine, "log_bus", self.bus), patch.object(
            voice_actions, "log_bus", self.bus
        ), patch.object(tesla_fleet, "execute", new_callable=AsyncMock) as command:
            command.return_value = {"ok": True, "response": {"result": True}}
            self.assertTrue((await router_engine.dispatch_category("climate", "打开空调"))["ok"])
            command.side_effect = ServiceError("未配置命令签名代理")
            self.assertFalse((await router_engine.dispatch_category("climate", "打开空调"))["ok"])
        self.bus.close()
        events = self.read_events()
        results = [entry for entry in events if entry["source"] == "CLIMATE"]
        self.assertEqual([entry["level"] for entry in results], ["OK", "ERR"])
        self.assertIn("auto_conditioning_start", results[0]["message"])
        self.assertIn("未配置命令签名代理", results[1]["message"])
        for entry in events:
            self.assertIsNotNone(datetime.fromisoformat(entry["timestamp"]).utcoffset())
        self.assertEqual([json.loads(line) for line in self.stderr.getvalue().splitlines()], events)
        # A fresh instance appends, preserving the earlier process's events.
        restarted = LogBus(log_dir=self.directory)
        self.addCleanup(restarted.close)
        await restarted.emit("INFO", "WS", "服务重新启动")
        self.assertEqual(self.read_events()[:-1], events)

    async def test_redaction_applies_to_file_stderr_history_and_websocket(self):
        ws = FakeWebSocket()
        await self.bus.connect(ws)
        message = (
            'Authorization: Bearer unknown-header-secret; '
            '{"client_secret": "unknown client secret", "TESLA_REFRESH_TOKEN": "unknown-refresh"} '
            "{'api_key': 'unknown-key', 'access_token': 'unknown-access'} "
            '?token=unknown-query&ok=1 configured-openai-secret\nsecond line'
        )
        await self.bus.emit("ERR", "NAVIGATION", message)
        for secret in ("unknown-header-secret", "unknown client secret", "unknown-refresh",
                       "unknown-key", "unknown-access", "unknown-query", "configured-openai-secret"):
            self.assertNotIn(secret, (self.directory / "events.log").read_text())
            self.assertNotIn(secret, self.stderr.getvalue())
            self.assertNotIn(secret, str(ws.entries))
            self.assertNotIn(secret, str(self.bus._history))
        self.assertEqual(len((self.directory / "events.log").read_text().splitlines()), 1)
        self.assertIn("second line", self.read_events()[0]["message"])
        self.assertEqual(set(ws.entries[0]), {"ts", "level", "source", "message"})
        self.assertRegex(ws.entries[0]["ts"], r"^\d\d:\d\d:\d\d$")
        self.assertEqual(ws.entries[0]["message"], self.read_events()[0]["message"])

    async def test_rotation_keeps_private_files_and_configured_limits(self):
        self.bus._get_logger()
        handler = next(handler for handler in self.bus._logger.handlers
                       if isinstance(handler, log_module._PrivateRotatingFileHandler))
        self.assertEqual(handler.maxBytes, 5 * 1024 * 1024)
        self.assertEqual(handler.backupCount, 5)
        self.bus.close()
        with patch.object(log_module, "LOG_MAX_BYTES", 280), patch.object(log_module, "LOG_BACKUP_COUNT", 2):
            for index in range(5):
                await self.bus.emit("OK", "TEST", f"event-{index} " + "x" * 100)
        self.bus.close()
        self.assertEqual({path.name for path in self.directory.iterdir()},
                         {"events.log", "events.log.1", "events.log.2"})
        self.assertIn("event-4", self.read_events()[0]["message"])
        self.assertIn("event-3", self.read_events(self.directory / "events.log.1")[0]["message"])
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        for path in self.directory.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    async def test_history_replay_and_dead_clients_keep_existing_protocol(self):
        for index in range(205):
            await self.bus.emit("INFO", "WS", str(index))
        ws = FakeWebSocket()
        await self.bus.connect(ws)
        self.assertTrue(ws.accepted)
        self.assertEqual(len(self.bus._history), 200)
        self.assertEqual([entry["message"] for entry in ws.entries], [str(index) for index in range(155, 205)])
        failed = FakeWebSocket(fail=True)
        self.bus._clients.add(failed)
        await self.bus.emit("ERR", "WS", "connection gone")
        self.assertNotIn(failed, self.bus._clients)
        self.assertEqual(ws.entries[-1]["message"], "connection gone")
        self.assertEqual(len(self.read_events()), 206)
        self.bus.disconnect(ws)
        self.assertNotIn(ws, self.bus._clients)

    async def test_file_open_failure_remains_visible_without_breaking_events(self):
        self.directory.parent.joinpath("not-a-directory").touch()
        self.bus = LogBus(log_dir=self.directory.parent / "not-a-directory" / "logs")
        self.addCleanup(self.bus.close)
        ws = FakeWebSocket()
        await self.bus.connect(ws)
        await self.bus.emit("ERR", "CLIMATE", "工具失败")
        self.assertIn("业务日志文件无法打开", self.stderr.getvalue())
        self.assertEqual(ws.entries[-1]["message"], "工具失败")

    async def test_app_log_dir_environment_is_used(self):
        with patch.dict(os.environ, {"APP_LOG_DIR": str(self.directory)}):
            self.bus = LogBus()
            self.addCleanup(self.bus.close)
            await self.bus.emit("INFO", "TEST", "configured directory")
        self.assertEqual(self.read_events()[0]["message"], "configured directory")

    async def test_default_directory_is_project_relative_and_existing_file_becomes_private(self):
        default = self.directory.parent / "app" / "data" / "logs"
        default.mkdir(parents=True)
        path = default / "events.log"
        path.write_text("")
        path.chmod(0o644)
        with patch.object(log_module, "PROJECT_ROOT", self.directory.parent):
            self.bus = LogBus()
            self.addCleanup(self.bus.close)
            await self.bus.emit("INFO", "TEST", "default directory")
        self.assertEqual(self.read_events(path)[0]["message"], "default directory")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


class RedactionTests(unittest.TestCase):
    def test_common_header_json_dict_and_query_spellings(self):
        for key in ("Authorization", "api_key", "OPENAI_API_KEY", "X-API-Key", "client_secret",
                    "access_token", "TESLA_ACCESS_TOKEN", "refresh_token", "HA_TOKEN", "BAIDU_MAP_AK",
                    "pin", "current_pin", "valet_pin", "password", "passcode", "ApiClientId", "ApiClientKey"):
            for value in (f"{key}=unconfigured-secret", f"'{key}': 'unconfigured secret'",
                          f'"{key}": "unconfigured secret"'):
                with self.subTest(value=value):
                    self.assertNotIn("unconfigured", redact(value))

    def test_numeric_pin_does_not_appear_in_any_supported_assignment(self):
        for value in ('{"pin": 8372}', "{'current_pin': '8372'}", '?pin=8372&ok=1',
                      'pin: 8372', 'ApiClientKey: private-charging-key'):
            with self.subTest(value=value):
                self.assertNotIn("8372", redact(value))
                self.assertNotIn("private-charging-key", redact(value))


if __name__ == "__main__":
    unittest.main()
