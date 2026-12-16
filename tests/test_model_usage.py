"""Accounting must stay independent of routing, speech and delivery."""
import asyncio
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.api.live_ws import _LiveBridge
from app.core import usage
from app.core.log_bus import LogBus
from app.services import place_context, trip_planner


class MeterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "events.log"
        self.bus = LogBus(log_dir=folder.name)
        self.addCleanup(self.bus.close)
        self.stderr = io.StringIO()
        for mocked in (patch("sys.stderr", self.stderr), patch.object(usage, "log_bus", self.bus),
                       patch.dict(os.environ, {"OPENAI_API_KEY": "private-credential"})):
            mocked.start()
            self.addCleanup(mocked.stop)

    def records(self):
        events = [json.loads(line) for line in self.path.read_text().splitlines()]
        self.assertTrue(all(event["source"] == "USAGE" for event in events))
        return [event["usage"] for event in events]

    def test_missing_is_not_zero_and_cache_is_a_subset(self):
        for cache in (None, True, -4, "12", 101):
            data = usage.counts({"input_tokens": 100, "output_tokens": 3,
                                 "input_tokens_details": {"cached_tokens": cache}})
            self.assertEqual(data["total_tokens"], 103)
            self.assertIsNone(data["cached_tokens"])
            self.assertIsNone(data["uncached_tokens"])
        self.assertEqual(usage.counts({"prompt_tokens": 100, "completion_tokens": 2,
                                      "prompt_tokens_details": {"cached_tokens": 0}})["uncached_tokens"], 100)
        self.assertTrue(all(v is None for v in usage.counts(None).values()))

    async def test_live_correlates_turns_and_counts_each_response_once(self):
        bridge = _LiveBridge(None, None)
        def event(kind, rid, **fields):
            bridge.collect_response_event({"delegation_id": "private-group", "event": {
                "type": "response." + kind, "response_id": rid,
                "response": {"id": rid, "model": "gpt-4.1-mini-2025-04-14", "usage": {
                    "input_tokens": 400, "input_tokens_details": {"cached_tokens": 300},
                    "output_tokens": 15, "total_tokens": 415, "extra": "private-text"}},
                **fields}})
        bridge.turns.current.number = 3
        event("created", "private-r1")
        event("output_item.done", "private-r1", item={"type": "function_call", "name": "navigate_place",
              "call_id": "private-cid", "arguments": "private-address"})
        event("completed", "private-r1")
        event("completed", "private-r1")
        event("created", "private-r2")
        bridge.close_requested = True
        event("completed", "private-r2")
        self.assertEqual(bridge.batches.qsize(), 1)
        rows = self.records()
        self.assertEqual([r["purpose"] for r in rows], ["live_tool", "live_response"])
        self.assertEqual(rows[0]["tool"], "navigate_place")
        self.assertEqual([r["turn"] for r in rows], [3, 3])
        self.assertEqual(rows[0]["delegation"], rows[1]["delegation"])
        self.assertNotEqual(rows[0]["request"], rows[1]["request"])
        self.assertEqual(rows[1]["uncached_tokens"], 100)
        self.assertEqual(rows[1]["total_tokens"], 415)
        self.assertNotIn("private-", self.path.read_text() + self.stderr.getvalue())

    async def test_audio_updates_and_unfinished_work_never_double_count(self):
        for closed in (False, True):
            meter = usage.SessionUsage("1234abcd", "gpt-live-1.1", "gpt-4.1-mini")
            meter.response({"type": "response.created", "response": {"id": "private-r"}})
            for n in (5, 10, 10):
                meter.audio({"type": "session.usage.updated", "usage": {"seconds": n}})
            if closed:
                meter.audio({"type": "session.closed", "usage": {"seconds": 12.5}})
            meter.finish()
            meter.finish()
        rows = self.records()
        self.assertEqual([r["status"] for r in rows], ["unfinished", "unconfirmed", "unfinished", "completed"])
        self.assertEqual([r["seconds"] for r in rows], [None, 10, None, 12.5])

    async def test_realtime_done_handles_cancel_and_deduplication(self):
        m = usage.SessionUsage("abcdef12", "gpt-realtime-2.1")
        for _ in range(2):
            m.response({"type": "response.done", "response": {"id": "private-id", "status": "cancelled",
                        "usage": {"input_tokens": 100, "output_tokens": 0, "total_tokens": 100}}})
        m.finish()
        row, = self.records()
        self.assertEqual((row["purpose"], row["status"], row["total_tokens"]), ("realtime", "cancelled", 100))

    async def test_bad_http_response_timeout_and_cancel_do_not_report_fake_zero(self):
        client = AsyncMock()
        url = "https://example.invalid/private-url"
        client.post.return_value = httpx.Response(429, json={"error": "private-response"})
        self.assertIs(await usage.post(client, url, purpose="web_search", json={"model": "gpt-4.1-mini"}),
                      client.post.return_value)
        for error in (httpx.ReadTimeout("private-url"), asyncio.CancelledError()):
            client.post.side_effect = error
            with self.assertRaises(type(error)):
                await usage.post(client, url, purpose="web_search", json={"model": "gpt-4.1-mini"})
        rows = self.records()
        self.assertEqual([r["status"] for r in rows], ["failed", "timeout", "cancelled"])
        self.assertTrue(all(r["total_tokens"] is None for r in rows))
        self.assertNotIn("private-", self.path.read_text())

    async def test_navigation_attribution_privacy_and_real_log_bus(self):
        viewer = AsyncMock()
        await self.bus.connect(viewer)
        result = {"id":"private-id", "model":"gpt-4.1-mini-2025-04-14",
                  "choices":[{"message":{"content":json.dumps({"index":1, "send":False, "reason":"private-text"})}}],
                  "usage":{"prompt_tokens": 500, "prompt_tokens_details":{"cached_tokens":128},
                           "completion_tokens":20, "total_tokens":520}}
        token = usage.scope.set(("4beef0619c7c", 2))
        try:
            with patch("httpx.AsyncClient") as factory:
                post = factory.return_value.__aenter__.return_value.post
                post.return_value = httpx.Response(200, json=result, request=httpx.Request("POST","https://example.invalid"))
                for extra in ({"mode":"navigate"}, {"via":[{}]}, {"via":[{}], "end":{}}, {}):
                    await trip_planner._choose("private-task", {"speech":"private-address", "options":[{}], **extra})
                await place_context._extract([], "private-address", "")
                self.assertEqual(post.await_count, 5)
        finally:
            usage.scope.reset(token)
        await asyncio.sleep(0)
        records = self.records()
        self.assertEqual([r["purpose"] for r in records],
                         ["single_place", "trip_destination", "trip_route", "trip_followup", "place_extract"])
        self.assertTrue(all((r["session"],r["turn"],r["uncached_tokens"]) == ("4beef061",2,372) for r in records))
        self.assertEqual(viewer.send_json.await_count, 5)
        self.assertNotIn("private-", self.path.read_text()+str(viewer.send_json.await_args_list))
        self.assertIn("缓存 128", viewer.send_json.await_args.args[0]["message"])

    async def test_no_failure_or_replay_when_log_sink_is_down(self):
        client = AsyncMock()
        client.post.return_value = httpx.Response(200, json={"usage":{"seconds": 3.0}})
        with patch.object(self.bus, "record_usage", side_effect=OSError("private")):
            with self.assertLogs("uvicorn.error", level="WARNING"):
                result = await usage.post(client, "https://example.invalid", purpose="place_audio",
                                          data={"model": "gpt-transcribe"})
        self.assertIs(result, client.post.return_value)
        client.post.assert_awaited_once()
