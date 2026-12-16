import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import WebSocketDisconnect
from websockets.exceptions import ConnectionClosedOK

from app.api import voice_ws


class Client:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.events = []
        self.close_codes = []
        self.receive_cancelled = False

    async def accept(self):
        pass

    async def close(self, code=1000):
        self.close_codes.append(code)

    async def receive_text(self):
        try:
            value = await self.incoming.get()
        except asyncio.CancelledError:
            self.receive_cancelled = True
            raise
        if isinstance(value, Exception):
            raise value
        return json.dumps(value)

    async def send_text(self, value):
        self.events.append(json.loads(value))

    async def send_json(self, value):
        self.events.append(value)

    def disconnect(self):
        self.incoming.put_nowait(WebSocketDisconnect())


class Upstream:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.sent = []
        self.closed = False
        self.receive_cancelled = False

    def feed(self, value):
        self.incoming.put_nowait(value)

    async def recv(self):
        try:
            value = await self.incoming.get()
        except asyncio.CancelledError:
            self.receive_cancelled = True
            raise
        if isinstance(value, Exception):
            raise value
        return json.dumps(value)

    async def send(self, value):
        self.sent.append(json.loads(value))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True


def call(call_id="call_1", arguments=None):
    return {"type": "function_call", "name": "body_router", "call_id": call_id,
            "arguments": arguments if arguments is not None else json.dumps({"intent": "锁车"})}


def done(calls=None, status="completed"):
    return {"type": "response.done", "response": {"id": "resp_1", "status": status, "output": calls or []}}


async def eventually(predicate):
    async def wait():
        while not predicate():
            await asyncio.sleep(0)
    await asyncio.wait_for(wait(), timeout=1)


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = Client()
        self.upstream = Upstream()
        self.settings = {"OPENAI_API_KEY": "test-secret-key"}
        self.patches = [
            patch.object(voice_ws, "connect", Mock(return_value=self.upstream)),
            patch.object(voice_ws, "get_setting", lambda key, default="": self.settings.get(key, default)),
            patch.object(voice_ws.log_bus, "emit", AsyncMock()),
        ]
        for p in self.patches:
            p.start()
        self.task = None

    async def asyncTearDown(self):
        if self.task and not self.task.done():
            self.client.disconnect()
            await asyncio.wait_for(self.task, timeout=1)
        for p in reversed(self.patches):
            p.stop()

    async def start(self, ready=True):
        self.task = asyncio.create_task(voice_ws.voice_bridge(self.client))
        await eventually(lambda: self.upstream.sent)
        if ready:
            self.upstream.feed({"type": "session.updated"})
            await eventually(lambda: any(e["type"] == "bridge.ready" for e in self.client.events))

    def response_count(self):
        return sum(e["type"] == "response.create" for e in self.upstream.sent)

    async def test_missing_key_reports_error_without_connecting(self):
        self.settings.clear()
        await voice_ws.voice_bridge(self.client)
        voice_ws.connect.assert_not_called()
        self.assertEqual(self.client.events[0]["type"], "bridge.error")
        self.assertIn("OPENAI_API_KEY", self.client.events[0]["error"]["message"])
        self.assertEqual(self.client.close_codes, [1011])

    async def test_default_voice_is_alloy(self):
        await self.start()
        session = self.upstream.sent[0]["session"]
        self.assertEqual(session["audio"]["output"]["voice"], "alloy")

    async def test_selected_voice_is_sent_to_upstream(self):
        self.settings["REALTIME_VOICE"] = "cedar"
        await self.start()
        session = self.upstream.sent[0]["session"]
        self.assertEqual(session["audio"]["output"]["voice"], "cedar")

    async def test_invalid_voice_reports_error_without_connecting(self):
        self.settings["REALTIME_VOICE"] = "unsupported-voice"
        await voice_ws.voice_bridge(self.client)
        voice_ws.connect.assert_not_called()
        self.assertEqual(self.client.events[0]["type"], "bridge.error")
        self.assertIn("REALTIME_VOICE 音色无效", self.client.events[0]["error"]["message"])
        self.assertEqual(self.client.close_codes, [1011])

    async def test_ready_requires_session_updated_and_disconnect_closes_upstream(self):
        await self.start(ready=False)
        self.upstream.feed({"type": "session.created"})
        await eventually(lambda: self.client.events)
        self.assertFalse(any(e["type"] == "bridge.ready" for e in self.client.events))
        vad = self.upstream.sent[0]["session"]["audio"]["input"]["turn_detection"]
        self.assertFalse(vad["create_response"])
        self.assertTrue(vad["interrupt_response"])
        self.upstream.feed({"type": "session.updated"})
        await eventually(lambda: any(e["type"] == "bridge.ready" for e in self.client.events))
        self.client.disconnect()
        await asyncio.wait_for(self.task, timeout=1)
        self.assertTrue(self.upstream.closed)
        self.assertTrue(self.upstream.receive_cancelled)
        self.assertEqual(self.client.close_codes, [1000])

    async def test_upstream_closure_cancels_client_reader(self):
        await self.start()
        self.upstream.feed(ConnectionClosedOK(None, None))
        await asyncio.wait_for(self.task, timeout=1)
        self.assertTrue(self.client.receive_cancelled)
        self.assertTrue(self.upstream.closed)

    async def test_slow_tools_do_not_block_audio_and_new_turn_waits_for_tools(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def dispatch(*args, **kwargs):
            started.set()
            await release.wait()
            return {"ok": True}

        with patch.object(voice_ws, "dispatch_category", side_effect=dispatch):
            await self.start()
            self.upstream.feed({"type": "response.created"})
            self.upstream.feed(done([call()]))
            await asyncio.wait_for(started.wait(), timeout=1)
            self.upstream.feed({"type": "input_audio_buffer.speech_started"})
            self.upstream.feed({"type": "response.output_audio.delta", "delta": "AAAA"})
            await eventually(lambda: any(e["type"] == "response.output_audio.delta" for e in self.client.events))
            self.upstream.feed({"type": "input_audio_buffer.speech_stopped"})
            self.upstream.feed({"type": "input_audio_buffer.committed"})
            await eventually(lambda: any(e["type"] == "input_audio_buffer.committed" for e in self.client.events))
            self.assertEqual(self.response_count(), 0)
            release.set()
            await eventually(lambda: self.response_count() == 1)
            outputs = [e for e in self.upstream.sent if e["type"] == "conversation.item.create"]
            self.assertEqual(len(outputs), 1)

    async def test_multiple_tool_outputs_create_one_continuation(self):
        with patch.object(voice_ws, "dispatch_category", AsyncMock(return_value={"ok": True})) as dispatch:
            await self.start()
            self.upstream.feed(done([call("one"), call("two"), call("two")]))
            await eventually(lambda: self.response_count() == 1)
            self.assertEqual(dispatch.await_count, 2)
            self.assertEqual(sum(e["type"] == "conversation.item.create" for e in self.upstream.sent), 2)

    async def test_cancelled_response_does_not_execute_tools(self):
        with patch.object(voice_ws, "dispatch_category", AsyncMock()) as dispatch:
            await self.start()
            self.upstream.feed({**call(), "type": "response.function_call_arguments.done"})
            self.upstream.feed(done([call()], status="cancelled"))
            await eventually(lambda: any(e["type"] == "response.done" for e in self.client.events))
            dispatch.assert_not_awaited()
            self.assertEqual(self.response_count(), 0)

    async def test_disconnect_cancels_inflight_tool(self):
        started, cancelled = asyncio.Event(), asyncio.Event()

        async def dispatch(*args, **kwargs):
            started.set()
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        with patch.object(voice_ws, "dispatch_category", side_effect=dispatch):
            await self.start()
            self.upstream.feed(done([call()]))
            await asyncio.wait_for(started.wait(), timeout=1)
            self.client.disconnect()
            await asyncio.wait_for(self.task, timeout=1)
            self.assertTrue(cancelled.is_set())
            self.assertTrue(self.upstream.closed)

    async def test_invalid_tool_arguments_return_failure_output(self):
        with patch.object(voice_ws, "dispatch_category", AsyncMock()) as dispatch:
            await self.start()
            self.upstream.feed(done([call(arguments="not json")]))
            await eventually(lambda: self.response_count() == 1)
            dispatch.assert_not_awaited()
            output = next(e["item"]["output"] for e in self.upstream.sent if e["type"] == "conversation.item.create")
            self.assertFalse(json.loads(output)["ok"])

    async def test_setup_error_is_reported_with_secret_redacted(self):
        await self.start(ready=False)
        self.upstream.feed({"type": "error", "error": {"message": "bad test-secret-key"}})
        await asyncio.wait_for(self.task, timeout=1)
        error = next(e for e in self.client.events if e["type"] == "bridge.error")
        self.assertNotIn("test-secret-key", error["error"]["message"])
        self.assertFalse(any(e["type"] == "bridge.ready" for e in self.client.events))
        self.assertTrue(self.upstream.closed)

    async def test_pending_and_active_response_gate_repeated_commits(self):
        await self.start()
        self.upstream.feed({"type": "input_audio_buffer.committed"})
        self.upstream.feed({"type": "input_audio_buffer.committed"})
        await eventually(lambda: sum(e["type"] == "input_audio_buffer.committed" for e in self.client.events) == 2)
        self.assertEqual(self.response_count(), 1)
        self.upstream.feed({"type": "response.created"})
        self.upstream.feed({"type": "input_audio_buffer.speech_started"})
        self.upstream.feed(done())
        await eventually(lambda: any(e["type"] == "response.done" for e in self.client.events))
        self.assertEqual(self.response_count(), 1)
        self.upstream.feed({"type": "input_audio_buffer.speech_stopped"})
        self.upstream.feed({"type": "input_audio_buffer.committed"})
        await eventually(lambda: self.response_count() == 2)

    async def test_model_generation_failure_reaches_frontend(self):
        await self.start()
        event = done(status="failed")
        event["response"]["status_details"] = {"error": {"message": "quota exhausted"}}
        self.upstream.feed(event)
        await asyncio.wait_for(self.task, timeout=1)
        self.assertTrue(any(e["type"] == "bridge.error" and "quota" in e["error"]["message"] for e in self.client.events))

    async def test_truncation_error_is_reported_without_losing_connection(self):
        await self.start()
        self.client.incoming.put_nowait({"type": "conversation.item.truncate", "item_id": "item_1",
                                         "content_index": 0, "audio_end_ms": 1500})
        await eventually(lambda: any(e["type"] == "conversation.item.truncate" for e in self.upstream.sent))
        truncation = next(e for e in self.upstream.sent if e["type"] == "conversation.item.truncate")
        self.upstream.feed({"type": "error", "error": {"code": "invalid_value", "message": "audio range",
                                                      "event_id": truncation["event_id"]}})
        await eventually(lambda: any(e["type"] == "error" for e in self.client.events))
        self.assertFalse(self.task.done())
        self.client.incoming.put_nowait({"type": "input_audio_buffer.append", "audio": "AAAA"})
        await eventually(lambda: any(e["type"] == "input_audio_buffer.append" for e in self.upstream.sent))


if __name__ == "__main__":
    unittest.main()
