"""Local repair-channel tests. No real API, credentials, audio or vehicle."""

import asyncio
import base64
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api import live_ws
from app.core.security import COOKIE_NAME
from app.main import app
from app.services import live_audio, live_repair


class Socket:
    def __init__(self, cookie="login-1", **params):
        self.cookies = {COOKIE_NAME: cookie}
        self.query_params = params
        self.incoming = asyncio.Queue()
        self.sent = asyncio.Queue()
        self.send_bytes = self.send_json = self.sent.put
        self.accept, self.close = AsyncMock(), AsyncMock()

    def receive_text(self):
        return self.incoming.get()

    def feed(self, **event):
        self.incoming.put_nowait(json.dumps(event))

    async def read(self):
        return await asyncio.wait_for(self.sent.get(), 1)


class RepairTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ring = live_repair.register(Socket(repair="1"))
        self.addCleanup(self.ring.close)

    async def subscriber(self):
        ws = Socket()
        ws.feed(key=self.ring.key)
        task = asyncio.create_task(live_ws.repair_audio(ws))
        self.assertEqual(await ws.read(), {"type": "ready"})
        return ws, task

    async def test_expiry_without_more_packets_and_storage_limits(self):
        self.assertLessEqual(live_repair._TTL, 5)
        with patch.object(live_repair, "_TTL", 0.015):
            for _ in range(100):
                self.ring.add(bytes(10))
            self.assertEqual(list(self.ring.frames), list(range(50, 100)))
            self.ring.add(bytes(live_repair._MAX_BYTES))
            self.assertEqual(list(self.ring.frames), [100])
            self.ring.add(bytes(live_repair._MAX_BYTES + 1))
            self.assertEqual(self.ring.seq, 102)
            self.assertEqual(self.ring.size, live_repair._MAX_BYTES)
            await asyncio.sleep(0.045)
            self.assertFalse(self.ring.frames)
            self.assertEqual(self.ring.size, 0)
            self.assertIsNone(self.ring.timer)

    async def test_reject_wrong_nonce_cookie_expired_or_second_subscriber(self):
        duplicate = live_repair.register(Socket(repair="1"))
        self.addCleanup(duplicate.close)
        self.assertNotEqual(duplicate.key, self.ring.key)
        self.assertEqual(len(base64.urlsafe_b64decode(self.ring.key + "==")), 16)
        for cookie, key in (("login-1", "missing"), ("login-2", self.ring.key), ("", self.ring.key)):
            ws = Socket(cookie)
            ws.feed(key=key)
            await asyncio.wait_for(live_ws.repair_audio(ws), 1)
            self.assertTrue(ws.sent.empty())
            ws.close.assert_awaited_once_with(code=1008)
        primary, task = await self.subscriber()
        extra = Socket()
        extra.feed(key=self.ring.key)
        await asyncio.wait_for(live_ws.repair_audio(extra), 1)
        self.assertTrue(extra.sent.empty())
        self.assertFalse(task.done())
        self.ring.active = lambda: False
        primary.feed(next=0)
        await asyncio.wait_for(task, 1)
        self.assertTrue(primary.sent.empty())

    async def test_only_requested_audio_no_other_metadata_and_cleanup_on_cancel(self):
        incoming = asyncio.Queue()
        upstream = AsyncMock()
        upstream.recv.side_effect = incoming.get
        main = Socket(audio="ima1", repair="1")
        audio = {"type": "session.output_audio.delta", "delta": "AAAAAA=="}
        mixed = {"type": "session.output_audio.delta", "delta": "AAE" + "A" * 40 + "A", "id": "private"}
        text = {"type": "session.output_transcript.delta", "delta": "文字绝不进入备通道"}
        with patch.object(live_audio, "negotiate", return_value=True), patch.object(
                live_audio, "encode_ima1", side_effect=[b"first", None, b"last"]):
            bridge = live_ws._LiveBridge(main, upstream)
            bridge.trace = Mock()
            task = asyncio.create_task(bridge.openai_to_client())
            for event in ({"type": "session.started"}, audio, text, mixed, audio):
                incoming.put_nowait(json.dumps(event))
            self.assertEqual(await main.read(), {"type": "session.started"})
            ready = await main.read()
            self.assertEqual(ready["repair"], bridge.repair.key)
            self.assertEqual([await main.read() for _ in range(4)], [b"first", text, mixed, b"last"])
            ws = Socket()
            ws.feed(key=ready["repair"])
            sub = asyncio.create_task(live_ws.repair_audio(ws))
            self.assertEqual(await ws.read(), {"type": "ready"})
            self.assertTrue(ws.sent.empty())
            ws.feed(next=1)
            self.assertEqual(await ws.read(), {"seq": 1, "delta": mixed["delta"]})
            self.assertEqual(await ws.read(), b"\x02\x00\x00\x00last")
            self.assertEqual(await ws.read(), {"type": "done"})
            ws.feed(next=3)
            self.assertEqual(await ws.read(), {"type": "done"})
            bridge.client_metadata({"type": "session.client_timing", "queue_ms": 100, "repaired_packets": 2})
            self.assertEqual(bridge.trace.event.call_args.kwargs["repaired_packets"], 2)
            upstream.send.assert_not_called()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(sub, 1)
            self.assertNotIn(ready["repair"], live_repair._streams)
            self.assertFalse(bridge.repair.frames)
            self.assertIsNone(bridge.repair.worker)
            self.assertIsNone(bridge.repair.timer)

    async def test_no_repair_without_ima_opt_in_and_auth(self):
        for ws in (Socket(repair="1"), Socket(audio="ima1"), Socket("", audio="ima1", repair="1")):
            upstream = AsyncMock()
            upstream.recv.side_effect = ['{"type":"session.started"}', '{"type":"session.closed"}']
            b = live_ws._LiveBridge(ws, upstream)
            b.usage = Mock()
            await b.openai_to_client()
            await ws.read()
            self.assertNotIn("repair", await ws.read())
            self.assertIsNone(b.repair)

    async def test_invalid_or_excessive_requests_close_only_repair(self):
        for bad in ({"next": True}, {"next": -1}, {"next": 2**32}, {"next": 0, "tool": "x"},
                    {"next": "x" * 150}, {"type": "session.close"}):
            ws, task = await self.subscriber()
            ws.feed(**bad)
            await asyncio.wait_for(task, 1)
            self.assertTrue(ws.sent.empty())
            self.assertFalse(self.ring.closed)
        ws, task = await self.subscriber()
        for _ in range(11):
            ws.feed(next=100)
        await asyncio.wait_for(task, 1)
        self.assertEqual(ws.sent.qsize(), 10)
        self.assertFalse(self.ring.closed)

    async def test_stalled_backup_does_not_block_primary_or_retain_subscription(self):
        self.ring.add(b"one")
        ws, task = await self.subscriber()
        started = asyncio.Event()

        async def stall(payload):
            started.set()
            await asyncio.Event().wait()

        ws.send_bytes = stall
        with patch.object(live_repair, "_SEND_TIMEOUT", 0.04):
            ws.feed(next=0)
            await asyncio.wait_for(started.wait(), 1)
            self.ring.add(b"two")
            self.assertEqual(self.ring.seq, 2)
            self.assertFalse(task.done())
            await asyncio.wait_for(task, 1)
        self.assertIsNone(self.ring.worker)
        self.assertFalse(self.ring.closed)
        ws, task = await self.subscriber()
        self.ring.close()
        await asyncio.wait_for(task, 1)
        self.assertFalse(self.ring.frames)

    async def test_stalled_primary_socket_still_feeds_repair_ring(self):
        incoming = asyncio.Queue()
        upstream = AsyncMock()
        upstream.recv.side_effect = incoming.get
        main = Socket(audio="ima1", repair="1")
        stalled = asyncio.Event()
        release = asyncio.Event()

        async def slow_send_bytes(payload):
            stalled.set()
            await release.wait()
            await main.sent.put(payload)

        main.send_bytes = slow_send_bytes
        audio = {"type": "session.output_audio.delta", "delta": "AAAAAA=="}
        with patch.object(live_audio, "negotiate", return_value=True), patch.object(
                live_audio, "encode_ima1", side_effect=[b"pkt0", b"pkt1", b"pkt2"]):
            bridge = live_ws._LiveBridge(main, upstream)
            task = asyncio.create_task(bridge.openai_to_client())
            incoming.put_nowait(json.dumps({"type": "session.started"}))
            self.assertEqual(await main.read(), {"type": "session.started"})
            ready = await main.read()
            for _ in range(3):
                incoming.put_nowait(json.dumps(audio))
            await asyncio.wait_for(stalled.wait(), 1)
            ws = Socket()
            ws.feed(key=ready["repair"])
            sub = asyncio.create_task(live_ws.repair_audio(ws))
            self.assertEqual(await ws.read(), {"type": "ready"})
            # Even while main.send_bytes is blocked on pkt0, pkt1 and pkt2 are
            # already in the repair ring and served over the backup socket.
            ws.feed(next=0)
            self.assertEqual(await ws.read(), b"\x00\x00\x00\x00pkt0")
            self.assertEqual(await ws.read(), b"\x01\x00\x00\x00pkt1")
            self.assertEqual(await ws.read(), b"\x02\x00\x00\x00pkt2")
            self.assertEqual(await ws.read(), {"type": "done"})
            release.set()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(sub, 1)


class RepairSecurityTests(unittest.TestCase):
    def test_route_shares_same_origin_and_session_guard(self):
        client = TestClient(app)
        for headers, code in (({}, 4401), ({"Origin": "https://other.example"}, 4403)):
            with self.assertRaises(WebSocketDisconnect) as error:
                with client.websocket_connect("/ws/live/repair", headers=headers):
                    self.fail("unauthenticated repair connection accepted")
            self.assertEqual(error.exception.code, code)
