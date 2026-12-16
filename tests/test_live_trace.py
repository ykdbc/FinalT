"""No external calls. Exercise the journal at the real Live turn boundaries."""
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from app.api import live_ws
from app.core import live_trace, security
from app.core.live_trace import LiveTrace
from app.services import public_search
from scripts.transcripts import records


class TraceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "private"
        self.path = self.folder / "transcripts.log"
        token = self.root / "local-code"
        token.write_text("private-login")
        for stub in (patch.dict(os.environ, {"APP_LOG_DIR": str(self.folder), "APP_TRANSCRIPT_LOG": "1",
                                             "TEXT_API_KEY": "text-secret"}, clear=True),
                     patch.object(security, "TOKEN_PATH", token)):
            stub.start()
            self.addCleanup(stub.stop)

    @staticmethod
    def delta(text, start=50, role="input"):
        return {"type": f"session.{role}_transcript.delta", "delta": text,
                "start_ms": start, "end_ms": start + 100}

    async def test_private_original_deltas_survive_disconnect_and_rotation(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), patch.object(live_trace, "LOG_MAX_BYTES", 860):
            t = LiveTrace("abc123456789")
            t.start()
            t.observe(self.delta("嗯，杭州的 "), 1)
            t.observe(self.delta("Apple Store！", 150), 1)
            t.observe(self.delta("好的。", 300, "output"), 1)
            t.observe({"type": "session.output_audio.delta", "delta": "private-raw-audio"}, 1)
            t.observe(self.delta("请保留我的空格 " + "甲" * 900, 800), 2)
            await t.finish(2, False)
        self.assertEqual(stderr.getvalue(), "")
        self.assertTrue(self.path.with_suffix(".log.1").exists())
        for p in self.folder.iterdir():
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            self.assertNotIn("private-raw-audio", p.read_text())
        rows = records(self.folder)
        self.assertEqual([r["kind"] for r in rows], ["user", "assistant", "user", "session_end"])
        self.assertEqual(rows[0]["text"], "嗯，杭州的 Apple Store！")
        self.assertEqual((rows[0]["start_ms"], rows[0]["end_ms"]), (50, 250))
        self.assertEqual(rows[1]["text"], "好的。")
        self.assertTrue(rows[2]["text"].endswith("甲" * 900))
        self.assertEqual(rows[-1]["status"], "disconnected")
        self.assertEqual({r["session"] for r in rows}, {"abc12345"})

    async def test_secrets_split_across_deltas_are_removed_before_disk(self):
        t = LiveTrace("ab123456")
        t.start()
        for part in ("text-", "secret，private-", "login，确认执行一二三", "四五六，验证码 160987，",
                     "sk-proj-", "fake1234567890，", "Bearer untrusted-value"):
            t.observe(self.delta(part), 1)
        await t.finish(1, True)
        data = self.path.read_text()
        for forbidden in ("text-secret", "private-login", "一二三", "四五六", "160987",
                          "fake1234567890", "untrusted-value"):
            self.assertNotIn(forbidden, data)
        self.assertIn("[REDACTED]", data)

    async def test_failure_does_not_emit_text_or_end_session(self):
        self.folder.write_text("not a directory")
        t = LiveTrace("ab123456")
        t.start()
        with self.assertLogs("uvicorn.error", "WARNING") as logs:
            t.observe(self.delta("私密转写内容"), 1)
            await t.finish(1, True)
        self.assertNotIn("私密转写内容", str(logs.output))
        self.assertEqual(len(logs.output), 1)

    async def test_disabled_session_writes_nothing(self):
        with patch.dict(os.environ, {"APP_TRANSCRIPT_LOG":"0"}):
            t = LiveTrace("ab123456")
            t.start()
            t.observe(self.delta("跳过"), 1)
            await t.finish(1, True)
        self.assertFalse(self.folder.exists())

    async def test_actual_bridge_keeps_both_turns_when_web_result_was_skipped(self):
        client, upstream = AsyncMock(), AsyncMock()
        b = live_ws._LiveBridge(client, upstream)
        b.external = AsyncMock()
        b.external.decide.return_value = ({"name": "search_web", "call_id": "1",
                                           "arguments": json.dumps({"query": "模拟检索词"})}, None)
        feed = asyncio.Queue()
        async def recv():
            return json.dumps(await feed.get())
        upstream.recv.side_effect = recv
        client.receive_text.side_effect = asyncio.Queue().get
        started, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def search(_):
            started.set()
            await release.wait()
            return {"ok":True, "answer":"网页原文不进日志", "sources":[{"url":"https://example.org"}]}

        async def client_received(e):
            if e.get("delta") == "嗯":finished.set()
        client.send_json.side_effect = client_received
        with patch.object(public_search, "search_web", search), patch.object(live_ws.log_bus, "emit", AsyncMock()):
            runner = asyncio.create_task(b.run())
            try:
                feed.put_nowait({"type":"session.started"})
                feed.put_nowait(self.delta("查一下来源"))
                feed.put_nowait({"type":"session.delegation.created", "delegation":{"target":"client","id":"d"}})
                await asyncio.wait_for(started.wait(), 2)
                feed.put_nowait(self.delta("嗯", 3000))
                await asyncio.wait_for(finished.wait(), 2)
                release.set()
                await asyncio.wait_for(b.batches.join(), 2)
                b.client_metadata({"type":"session.client_timing", "queue_ms":82, "underruns":2,
                                   "underrun_ms":303,"max_gap_ms":490,"audio":"arbitrary-private"})
            finally:
                feed.put_nowait({"type": "session.closed"})
                await asyncio.wait_for(runner, 2)
        rows = records(self.folder)
        self.assertEqual([(r["text"],r["turn"]) for r in rows if r["kind"]=="user"],
                         [("查一下来源",1),("嗯",2)])
        event, = [r for r in rows if r["kind"]=="tool_result"]
        self.assertEqual((event["tool"],event["turn"],event["status"],event["current_turn"]),
                         ("search_web",1,"superseded",2))
        self.assertEqual(next(r for r in rows if r["kind"]=="commentary")["status"], "superseded")
        self.assertEqual(next(r for r in rows if r["kind"]=="audio_timing")["underrun_ms"],303)
        self.assertEqual(rows[-1]["status"],"closed")
        for value in ("网页原文", "模拟检索词", "arbitrary-private"):
            self.assertNotIn(value,self.path.read_text())
        b.external.report.assert_not_awaited()
