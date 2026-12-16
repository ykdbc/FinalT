import asyncio
import base64
import json
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi import WebSocketDisconnect

from app.api import live_ws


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


def nested(event, delegation="delegate_1"):
    return {"type": "response.event", "delegation_id": delegation, "event": event}


def function_call(call_id="call_1", name="body_router", arguments=None):
    return {"type": "function_call", "call_id": call_id, "name": name,
            "arguments": arguments if arguments is not None else json.dumps({"intent": "锁车"})}


async def eventually(predicate):
    async def wait():
        while not predicate():
            await asyncio.sleep(0)
    await asyncio.wait_for(wait(), timeout=1)


class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = Client()
        self.upstream = Upstream()
        self.settings = {"OPENAI_API_KEY": "test-secret-key"}
        self.patches = [
            patch.object(live_ws, "connect", Mock(return_value=self.upstream)),
            patch.object(live_ws, "get_setting", lambda key, default="": self.settings.get(key, default)),
            patch.object(live_ws.log_bus, "emit", AsyncMock()),
            patch.object(live_ws, "dispatch_category", AsyncMock(return_value={"ok": True})),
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
        self.task = asyncio.create_task(live_ws.live_bridge(self.client))
        await eventually(lambda: self.upstream.sent)
        if ready:
            self.upstream.feed({"type": "session.started", "session": {"id": "live_1"}})
            await eventually(lambda: any(e["type"] == "bridge.ready" for e in self.client.events))

    def response(self, calls, response_id="resp_1", delegation="delegate_1", status="completed"):
        self.upstream.feed(nested({"type": "response.created", "response": {"id": response_id}}, delegation))
        for item in calls:
            self.upstream.feed(nested({"type": "response.output_item.done", "response_id": response_id,
                                       "item": item}, delegation))
        self.upstream.feed(nested({"type": "response." + status,
                                   "response": {"id": response_id, "status": status, "output": []}}, delegation))

    def sent(self, etype):
        return [event for event in self.upstream.sent if event["type"] == etype]

    async def test_session_configuration_and_url_use_live_protocol(self):
        await self.start()
        live_ws.connect.assert_called_once_with(
            "wss://api.openai.com/v1/live/sessions",
            additional_headers={"Authorization": "Bearer test-secret-key"}, open_timeout=10, close_timeout=3)
        start = self.upstream.sent[0]
        self.assertEqual(start["type"], "session.start")
        session = start["session"]
        self.assertEqual(session["model"], "gpt-live-1.1")
        self.assertEqual(session["audio"], {"format": {"type": "audio/pcm", "rate": 24000},
                                            "output": {"voice": "marin"}})
        backend = session["delegation"]["responses"]
        self.assertEqual(backend["model"], "gpt-4.1-mini")
        self.assertEqual(backend["tools"], live_ws.ROUTER_TOOLS)
        self.assertTrue(backend["parallel_tool_calls"])
        self.assertIn("缓存只报上次记录值", session["instructions"])
        self.assertIn("北京时间", backend["instructions"])

    async def test_ready_only_after_session_started(self):
        await self.start(ready=False)
        self.upstream.feed({"type": "session.updated"})
        await eventually(lambda: self.client.events)
        self.assertFalse(any(e["type"] == "bridge.ready" for e in self.client.events))
        self.client.incoming.put_nowait({"type": "session.input_audio.append", "audio": "AAAA"})
        self.upstream.feed({"type": "session.started"})
        await eventually(lambda: any(e["type"] == "bridge.ready" for e in self.client.events))
        self.assertEqual(self.client.events[-2]["type"], "session.started")
        self.assertEqual(self.client.events[-1]["type"], "bridge.ready")

    async def test_missing_key_and_invalid_voice_do_not_connect(self):
        self.settings.clear()
        await live_ws.live_bridge(self.client)
        live_ws.connect.assert_not_called()
        self.assertEqual(self.client.close_codes, [1011])
        self.settings["OPENAI_API_KEY"] = "test-secret-key"
        self.settings["LIVE_VOICE"] = "alloy"
        await live_ws.live_bridge(self.client)
        live_ws.connect.assert_not_called()
        self.assertIn("LIVE_VOICE", self.client.events[-1]["error"]["message"])

    async def test_custom_base_and_supported_voice(self):
        self.settings.update(OPENAI_BASE_URL="http://localhost:8080/proxy/v1/", LIVE_VOICE="harema")
        await self.start()
        self.assertEqual(live_ws.connect.call_args.args[0], "ws://localhost:8080/proxy/v1/live/sessions")
        self.assertEqual(self.upstream.sent[0]["session"]["audio"]["output"]["voice"], "harema")

    async def test_invalid_base_rejected_before_credentials_sent(self):
        self.settings["OPENAI_BASE_URL"] = "https://user:password@example.com/v1?key=bad"
        await live_ws.live_bridge(self.client)
        live_ws.connect.assert_not_called()
        self.assertEqual(self.client.close_codes, [1011])

    async def test_continuous_audio_and_silent_output_are_forwarded(self):
        await self.start()
        self.client.incoming.put_nowait({"type": "session.input_audio.append", "audio": "AAAA"})
        output = {"type": "session.output_audio.delta", "delta": "AAAA"}
        transcript = {"type": "session.input_transcript.delta", "delta": "你好", "start_ms": 0, "end_ms": 100}
        self.upstream.feed(output)
        self.upstream.feed(transcript)
        await eventually(lambda: self.sent("session.input_audio.append") and transcript in self.client.events)
        self.assertIn(output, self.client.events)
        self.assertEqual(self.sent("session.input_audio.append"), [{"type": "session.input_audio.append", "audio": "AAAA"}])
        self.assertFalse(self.sent("response.cancel"))

    async def test_completed_item_executes_route_and_returns_responses_output(self):
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "锁车"})
        self.response([function_call()])
        await eventually(lambda: self.sent("response.create"))
        live_ws.dispatch_category.assert_awaited_once()
        self.assertEqual(live_ws.dispatch_category.await_args.args, ("body", "锁车"))
        self.assertTrue(live_ws.dispatch_category.await_args.kwargs["context_id"])
        output = self.sent("response.item.create")[0]
        self.assertEqual(output["item"]["type"], "function_call_output")
        self.assertEqual(output["item"]["call_id"], "call_1")
        self.assertEqual(json.loads(output["item"]["output"]), {"ok": True})
        self.assertTrue(output["event_id"])
        self.assertFalse(self.sent("conversation.item.create"))

    async def test_response_created_tracks_id_when_item_omits_it(self):
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "锁车"})
        self.upstream.feed(nested({"type": "response.created", "response": {"id": "resp_1"}}))
        self.upstream.feed(nested({"type": "response.output_item.done", "item": function_call()}))
        self.upstream.feed(nested({"type": "response.completed", "response": {"id": "resp_1", "output": []}}))
        await eventually(lambda: self.sent("response.create"))
        live_ws.dispatch_category.assert_awaited_once()

    async def test_arguments_done_and_uncompleted_responses_do_not_execute(self):
        await self.start()
        self.upstream.feed(nested({"type": "response.function_call_arguments.done", "call_id": "args_only",
                                   "arguments": '{"intent":"锁车"}'}))
        self.response([function_call()], status="incomplete")
        marker = {"type": "session.output_transcript.delta", "delta": "等一下"}
        self.upstream.feed(marker)
        await eventually(lambda: marker in self.client.events)
        live_ws.dispatch_category.assert_not_awaited()
        self.assertFalse(self.sent("response.create"))

    async def test_multiple_calls_return_all_results_before_one_continuation(self):
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "查询车辆列表和账户地区"})
        self.response([function_call("call_1", "queries_router", '{"intent":"查询车辆列表"}'),
                       function_call("call_2", "account_router", '{"intent":"查询账户地区"}')])
        await eventually(lambda: self.sent("response.create"))
        types = [e["type"] for e in self.upstream.sent]
        self.assertEqual(types[-3:], ["response.item.create", "response.item.create", "response.create"])
        self.assertEqual(live_ws.dispatch_category.await_count, 2)

    async def test_duplicate_call_is_never_executed_twice(self):
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "锁车"})
        self.response([function_call(), function_call()])
        await eventually(lambda: self.sent("response.create"))
        self.response([function_call()], response_id="resp_2")
        marker = {"type": "session.output_transcript.delta", "delta": "好了"}
        self.upstream.feed(marker)
        await eventually(lambda: marker in self.client.events)
        live_ws.dispatch_category.assert_awaited_once()
        self.assertEqual(len(self.sent("response.item.create")), 1)
        self.assertEqual(len(self.sent("response.create")), 1)

    async def test_interruption_keeps_background_tool_and_live_audio_running(self):
        entered, release, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def slow_tool(*args, **kwargs):
            entered.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise
            return {"ok": True, "data_source": "cached", "battery_updated_at": "2026-12-12T00:00:00Z"}

        live_ws.dispatch_category.side_effect = slow_tool
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "锁车"})
        self.response([function_call()])
        await asyncio.wait_for(entered.wait(), timeout=1)
        for event in [{"type": "session.input_transcript.delta", "delta": "等一下"},
                      {"type": "session.output_audio.delta", "delta": "AAAA"}]:
            self.upstream.feed(event)
        self.client.incoming.put_nowait({"type": "session.input_audio.append", "audio": "AQABAA=="})
        await eventually(lambda: self.sent("session.input_audio.append"))
        self.assertFalse(cancelled.is_set())
        self.assertFalse(self.sent("response.create"))
        release.set()
        await eventually(lambda: self.sent("response.create"))
        self.assertFalse(cancelled.is_set())
        self.assertEqual(json.loads(self.sent("response.item.create")[0]["item"]["output"])["data_source"], "cached")

    async def test_invalid_tool_arguments_and_unknown_tool_return_errors(self):
        await self.start()
        self.response([function_call("bad_args", arguments='{"intent":""}'),
                       function_call("unknown", name="delete_everything")])
        await eventually(lambda: self.sent("response.create"))
        live_ws.dispatch_category.assert_not_awaited()
        outputs = [json.loads(e["item"]["output"]) for e in self.sent("response.item.create")]
        self.assertEqual([r["ok"] for r in outputs], [False, False])

    async def test_tool_errors_redact_keys_and_continue(self):
        live_ws.dispatch_category.side_effect = RuntimeError("bad test-secret-key")
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "锁车"})
        self.response([function_call()])
        await eventually(lambda: self.sent("response.create"))
        result = json.loads(self.sent("response.item.create")[0]["item"]["output"])
        self.assertFalse(result["ok"])
        self.assertNotIn("test-secret-key", result["error"])

    async def test_async_responses_configuration_error_is_not_silently_ignored(self):
        await self.start()
        self.upstream.feed({"type": "error", "error": {"code": "responses_validation_failed",
                                                      "message": "bad test-secret-key"}})
        await asyncio.wait_for(self.task, timeout=1)
        self.assertEqual(self.client.close_codes, [1011])
        self.assertEqual(self.client.events[-1]["type"], "bridge.error")
        self.assertNotIn("test-secret-key", json.dumps(self.client.events))
        self.assertTrue(self.upstream.closed)

    async def test_nested_backend_failure_is_redacted_before_forwarding(self):
        await self.start()
        self.upstream.feed(nested({"type": "response.failed", "response": {"id": "resp_1",
                                   "error": {"message": "failed test-secret-key"}}}))
        await asyncio.wait_for(self.task, timeout=1)
        self.assertNotIn("test-secret-key", json.dumps(self.client.events))
        self.assertEqual(self.client.close_codes, [1011])

    async def test_disconnect_cancels_workers_and_releases_upstream(self):
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def slow_tool(*args, **kwargs):
            entered.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        live_ws.dispatch_category.side_effect = slow_tool
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "锁车"})
        self.response([function_call()])
        await asyncio.wait_for(entered.wait(), timeout=1)
        self.client.disconnect()
        await asyncio.wait_for(self.task, timeout=1)
        self.assertTrue(cancelled.is_set())
        self.assertTrue(self.upstream.receive_cancelled)
        self.assertTrue(self.upstream.closed)
        self.assertEqual(len(self.sent("session.close")), 1)
        self.assertFalse(self.sent("response.item.create"))

    async def test_end_conversation_notifies_once_and_waits_for_session_close(self):
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "金豆，先休息吧。"})
        call = function_call("done", "end_conversation", "{}")
        self.response([call, call])
        await eventually(lambda: self.sent("session.close"))
        self.assertEqual(self.client.events[-1], {"type": "bridge.conversation.end"})
        output = self.sent("response.item.create")[0]["item"]
        self.assertTrue(json.loads(output["output"])["end_conversation"])
        self.assertFalse(self.sent("response.create"))
        self.assertFalse(self.task.done())
        self.client.incoming.put_nowait({"type": "session.close"})
        self.response([function_call("done2", "end_conversation", "{}")], "resp_2")
        self.upstream.feed({"type": "session.closed"})
        await asyncio.wait_for(self.task, timeout=1)
        self.assertEqual(self.client.events.count({"type": "bridge.conversation.end"}), 1)
        self.assertEqual(len(self.sent("session.close")), 1)
        self.assertEqual(self.client.close_codes, [1000])
        live_ws.dispatch_category.assert_not_awaited()

    async def test_end_conversation_requires_valid_completed_function_not_text(self):
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "没事了"})
        self.upstream.feed({"type": "bridge.conversation.end"})
        self.response([function_call("incomplete", "end_conversation", "{}")], status="incomplete")
        self.response([function_call("invalid", "end_conversation", '{"extra":true}')], "resp_2")
        await eventually(lambda: self.sent("response.create"))
        self.assertFalse(json.loads(self.sent("response.item.create")[0]["item"]["output"])["ok"])
        self.assertFalse(self.sent("session.close"))
        self.assertNotIn({"type": "bridge.conversation.end"}, self.client.events)
        live_ws.dispatch_category.assert_not_awaited()

    async def test_end_conversation_is_not_mixed_with_a_vehicle_request(self):
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "查询车辆列表"})
        self.response([function_call("end", "end_conversation", "{}"),
                       function_call("query", "queries_router", '{"intent":"查询车辆列表"}')])
        await eventually(lambda: self.sent("response.create"))
        outputs = [json.loads(e["item"]["output"]) for e in self.sent("response.item.create")]
        self.assertEqual([r["ok"] for r in outputs], [False, True])
        live_ws.dispatch_category.assert_awaited_once()
        self.assertFalse(self.sent("session.close"))
        self.assertNotIn({"type": "bridge.conversation.end"}, self.client.events)

    async def test_stale_end_conversation_does_not_interrupt_new_question(self):
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "先这样吧", "end_ms": 700})
        self.upstream.feed({"type": "session.delegation.created", "delegation": {"id": "old"}})
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "等一下，我还有个问题", "start_ms": 3000})
        self.response([function_call("end", "end_conversation", "{}")], delegation="old")
        await eventually(lambda: self.sent("response.create"))
        self.assertNotIn({"type": "bridge.conversation.end"}, self.client.events)
        self.assertFalse(self.sent("session.close"))
        self.client.incoming.put_nowait({"type": "session.input_audio.append", "audio": "AAAA"})
        await eventually(lambda: self.sent("session.input_audio.append"))
        live_ws.dispatch_category.assert_not_awaited()

    async def test_graceful_close_waits_for_session_closed(self):
        await self.start()
        self.client.incoming.put_nowait({"type": "session.close"})
        await eventually(lambda: self.sent("session.close"))
        self.assertFalse(self.task.done())
        self.upstream.feed({"type": "session.closed", "usage": {"seconds": 3}})
        await asyncio.wait_for(self.task, timeout=1)
        self.assertEqual(self.client.events[-1]["type"], "session.closed")
        self.assertEqual(self.client.close_codes, [1000])

    async def test_graceful_close_finishes_accepted_tool_before_close(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def slow_tool(*args, **kwargs):
            entered.set()
            await release.wait()
            return {"ok": True}

        live_ws.dispatch_category.side_effect = slow_tool
        await self.start()
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": "锁车"})
        self.response([function_call()])
        await asyncio.wait_for(entered.wait(), timeout=1)
        self.client.incoming.put_nowait({"type": "session.close"})
        await asyncio.sleep(0)
        self.assertFalse(self.sent("session.close"))
        release.set()
        await eventually(lambda: self.sent("session.close"))
        self.assertEqual([e["type"] for e in self.upstream.sent][-3:],
                         ["response.item.create", "response.create", "session.close"])
        self.upstream.feed({"type": "session.closed"})
        await asyncio.wait_for(self.task, timeout=1)

    async def test_browser_cannot_inject_tool_results_or_realtime_commands(self):
        await self.start()
        self.client.incoming.put_nowait({"type": "response.create"})
        await asyncio.wait_for(self.task, timeout=1)
        self.assertEqual(self.client.close_codes, [1011])
        self.assertFalse(self.sent("response.create"))

    async def test_early_read_without_delegation_and_later_tool_share_one_get(self):
        await self.start()
        with patch("app.services.tesla.get_climate_state", AsyncMock(return_value={
            "climate_state": {"inside_temp": 21.5, "driver_temp_setting": 24}})) as read:
            for text in ["帮我查一下", "当前车辆", "温度"]:
                self.upstream.feed({"type": "session.input_transcript.delta", "delta": text})
            await eventually(lambda: self.sent("session.commentary.append"))
            update = self.sent("session.commentary.append")[0]
            self.assertIn("21.5", update["content"])
            self.assertNotIn("24", update["content"])
            self.assertIsNone(update["delegation_id"])
            self.response([function_call(name="queries_router", arguments='{"intent":"查询温度"}')])
            await eventually(lambda: self.sent("response.create"))
            self.assertTrue(json.loads(self.sent("response.item.create")[0]["item"]["output"])["already_announced"])
            read.assert_awaited_once()
            live_ws.dispatch_category.assert_not_awaited()

    async def test_changed_fragment_suppresses_stale_result_and_never_initiates_control(self):
        entered = asyncio.Event()
        async def slow():
            entered.set()
            await asyncio.sleep(10)
        await self.start()
        with patch("app.services.tesla.get_climate_state", side_effect=slow):
            self.upstream.feed({"type": "session.input_transcript.delta", "delta": "查一下车内温度"})
            await asyncio.wait_for(entered.wait(), timeout=1)
            self.upstream.feed({"type": "session.input_transcript.delta", "delta": "不，先别查了"})
            marker = {"type":"session.output_audio.delta","delta":"AAAA"}
            self.upstream.feed(marker)
            await eventually(lambda: marker in self.client.events)
            self.assertFalse(self.sent("session.commentary.append"))
            live_ws.dispatch_category.assert_not_awaited()

    async def test_live_uses_original_side_and_prevents_duplicate_calls(self):
        await self.start()
        self.upstream.feed({"type":"session.input_transcript.delta","delta":"只打开左侧车窗"})
        self.response([function_call("a", arguments='{"intent":"四窗通风"}'),
                       function_call("b", arguments='{"intent":"四窗通风"}')])
        await eventually(lambda: self.sent("response.create"))
        live_ws.dispatch_category.assert_awaited_once()
        self.assertEqual(live_ws.dispatch_category.await_args.args, ("body","只打开左侧车窗"))
        self.assertFalse(json.loads(self.sent("response.item.create")[1]["item"]["output"])["ok"])

    async def test_no_original_transcript_no_navigation_or_confirmation(self):
        await self.start()
        self.response([function_call("a","navigation_router",'{"intent":"导航到北纬31东经121"}'),
                       function_call("b","body_router",'{"intent":"确认执行123456"}')])
        await eventually(lambda: self.sent("response.create"))
        live_ws.dispatch_category.assert_not_awaited()
        self.assertTrue(all(not json.loads(i["item"]["output"])["ok"] for i in self.sent("response.item.create")))

    async def test_live_announces_wake_progress_once_per_turn(self):
        await self.start()
        async def trigger_wake(*args, **kwargs):
            notifier = live_ws.wake_notifier.get()
            self.assertIsNotNone(notifier)
            await notifier()
            await notifier()
            return {"ok": True}
        live_ws.dispatch_category.side_effect = trigger_wake
        self.upstream.feed({"type":"session.input_transcript.delta","delta":"打开后备箱","start_ms":100,"end_ms":600})
        self.response([function_call(arguments='{"intent":"打开后备箱"}')])
        await eventually(lambda: self.sent("response.create"))
        wake_notes = [e for e in self.sent("session.commentary.append") if "休眠" in e.get("content", "")]
        self.assertEqual(len(wake_notes), 1)
        self.assertIsNone(wake_notes[0]["delegation_id"])
        self.assertEqual(live_ws.dispatch_category.await_args.args, ("body", "打开后备箱"))

    async def test_only_matching_location_is_consumed_and_metadata_never_goes_upstream(self):
        await self.start()
        async def get_point(*args, **kwargs):
            self.assertEqual(await live_ws.location_provider.get()(), {"lat":31.25, "lon":121.5})
            return {"ok":True}
        live_ws.dispatch_category.side_effect = get_point
        self.upstream.feed({"type":"session.input_transcript.delta","delta":"关闭全部车窗"})
        self.response([function_call(arguments='{"intent":"关闭全部车窗"}')])
        await eventually(lambda: any(i["type"]=="bridge.location.request" for i in self.client.events))
        request_id = next(i["request_id"] for i in self.client.events if i["type"]=="bridge.location.request")
        for value in ({"type":"session.client_location","request_id":"old","lat":30,"lon":120},
                      {"type":"session.client_timing","queue_ms":122,"text_to_pcm_ms":-42,"caption":"private"},
                      {"type":"session.client_location","request_id":request_id,"lat":31.25,"lon":121.5}):
            self.client.incoming.put_nowait(value)
        await eventually(lambda: self.sent("response.create"))
        self.assertTrue(json.loads(self.sent("response.item.create")[0]["item"]["output"])["ok"])
        self.assertFalse(self.sent("session.client_location"))
        self.assertFalse(self.sent("session.client_timing"))
        self.assertNotIn("121.5", json.dumps(self.upstream.sent))
        self.assertNotIn("private", json.dumps(self.upstream.sent))


class PacerClock:
    def __init__(self):
        self.now = 100.0
        self.waits = []

    def __call__(self):
        return self.now

    async def sleep(self, delay):
        self.waits.append(delay)
        self.now += delay


class LiveInputPacingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.clock = PacerClock()
        self.pacer = live_ws._LiveInputPacer(clock=self.clock, sleep=self.clock.sleep)
        self.sent = []

    async def send(self, event):
        self.sent.append((self.clock(), base64.b64decode(event["audio"], validate=True), event))

    async def forward(self, pcm):
        await self.pacer.forward(base64.b64encode(pcm).decode("ascii"), self.send)

    def assert_rate_and_bytes(self, pcm):
        self.assertEqual(b"".join(chunk for _, chunk, _ in self.sent), pcm)
        self.assertTrue(all(len(chunk) <= 4800 for _, chunk, _ in self.sent))
        first = self.sent[0][0]
        consumed = 0
        for timestamp, chunk, event in self.sent:
            consumed += len(chunk)
            self.assertEqual(event["type"], "session.input_audio.append")
            # One small write may lead the clock; no accumulated five-second
            # bursts or faster-than-real-time backlog drains are permitted.
            self.assertLessEqual(consumed, 4800 + (timestamp - first) * 48000 * 1.1 + 0.001)

    async def test_normal_realtime_packets_add_no_wait(self):
        pcm = bytes(range(240)) * 4  # 20 ms at 24 kHz PCM16 mono.
        encoded = base64.b64encode(pcm).decode("ascii")
        for _ in range(200):
            await self.forward(pcm)
            self.clock.now += 0.02
        self.assertEqual(self.clock.waits, [])
        self.assertEqual(len(self.sent), 200)
        self.assertTrue(all(event["audio"] == encoded for _, _, event in self.sent))

    async def test_backlog_is_smoothed_at_safe_speed_without_losing_bytes(self):
        pcm = bytes(range(256)) * 188
        await self.forward(pcm)
        self.assert_rate_and_bytes(pcm)
        self.assertGreater(len(self.clock.waits), 0)
        self.assertAlmostEqual(self.sent[1][0] - self.sent[0][0], 0.1 / 1.1)
        self.assertGreater(self.sent[-1][0] - self.sent[0][0], 0.8)

    async def test_near_maximum_incoming_packet_is_split_without_drops(self):
        pcm = bytes(range(256)) * 3072  # 786432 bytes / 16.384 seconds.
        self.assertLessEqual(len(base64.b64encode(pcm)), 1_048_576)
        await self.forward(pcm)
        self.assert_rate_and_bytes(pcm)
        self.assertGreater(len(self.sent), 150)
        self.assertGreater(self.sent[-1][0] - self.sent[0][0], 14)

    async def test_idle_cannot_accumulate_credit_for_a_later_burst(self):
        await self.forward(bytes(960))
        self.clock.now += 3600
        self.sent.clear()
        self.clock.waits.clear()
        before = self.clock()
        pcm = bytes(48000)
        await self.forward(pcm)
        self.assertEqual(self.sent[0][0], before)
        self.assert_rate_and_bytes(pcm)
        self.assertGreater(self.sent[-1][0] - before, 0.8)

    async def test_silent_pcm_is_counted_and_preserved_instead_of_buying_credit(self):
        pcm = bytes(48000 * 2)
        await self.forward(pcm)
        self.assert_rate_and_bytes(pcm)
        self.assertGreater(self.sent[-1][0] - self.sent[0][0], 1.7)

    async def test_irregular_packet_sizes_are_measured_by_decoded_bytes(self):
        parts = [bytes(n) for n in (2, 174, 960, 4800, 10000, 26)]
        for part in parts:
            await self.forward(part)
        self.assert_rate_and_bytes(b"".join(parts))

    async def test_invalid_encoding_and_empty_audio_are_rejected(self):
        for invalid in ("?invalid?", "", "!!!!"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    await self.pacer.forward(invalid, self.send)
        self.assertEqual(self.sent, [])

    async def test_wait_does_not_hold_send_lock_or_block_tools_interruptions_or_output(self):
        client, upstream = Client(), Upstream()
        bridge = live_ws._LiveBridge(client, upstream)
        bridge.ready = True
        waiting, release = asyncio.Event(), asyncio.Event()
        async def pause(delay):
            waiting.set()
            await release.wait()
            self.clock.now += delay
        bridge.input_pacer = live_ws._LiveInputPacer(clock=self.clock, sleep=pause)
        client.incoming.put_nowait({"type": "session.input_audio.append", "audio": base64.b64encode(bytes(9600)).decode("ascii")})
        microphone = asyncio.create_task(bridge.client_to_openai())
        output = asyncio.create_task(bridge.openai_to_client())
        try:
            await asyncio.wait_for(waiting.wait(), 1)
            self.assertFalse(bridge.send_lock.locked())
            tool = {"type": "response.item.create", "item": {"type": "function_call_output", "output": "{}"}}
            await asyncio.wait_for(bridge.send(tool), 1)
            upstream.feed({"type": "session.input_transcript.delta", "delta": "等一下"})
            audio_out = {"type": "session.output_audio.delta", "delta": "AAAA"}
            upstream.feed(audio_out)
            await eventually(lambda: audio_out in client.events)
            self.assertIn(tool, upstream.sent)
            self.assertTrue(any(e.get("delta") == "等一下" for e in client.events))
            self.assertEqual(len([e for e in upstream.sent if e["type"] == "session.input_audio.append"]), 1)
            release.set()
            await eventually(lambda: len([e for e in upstream.sent if e["type"] == "session.input_audio.append"]) == 2)
            transmitted = b"".join(base64.b64decode(e["audio"]) for e in upstream.sent if e["type"] == "session.input_audio.append")
            self.assertEqual(transmitted, bytes(9600))
        finally:
            microphone.cancel()
            output.cancel()
            await asyncio.gather(microphone, output, return_exceptions=True)
            await bridge.turns.close()


class ExternalDelegationTests(unittest.IsolatedAsyncioTestCase):
    """Exercise the real bridge and tool validation without any external I/O."""

    async def asyncSetUp(self):
        self.client, self.upstream = Client(), Upstream()
        self.execute = AsyncMock(return_value={"ok": True, "state_verified": True})
        self.requests = []
        self.tool = function_call("reusable", "set_cabin_temperature",
                                  '{"driver_temp":23,"passenger_temp":23}')
        self.fail = None
        self.wait = None
        original = httpx.AsyncClient

        async def respond(req):
            self.requests.append(req)
            if self.wait:
                await self.wait.wait()
            if self.fail == len(self.requests):
                return httpx.Response(401, json={"error": "secret-from-upstream"})
            body = json.loads(req.content)
            last_input = body.get("input", [])[-1]["content"] if isinstance(body.get("input"), list) and body["input"] else ""
            if "tools" in body and last_input == "取消":
                item = {"type": "message", "content": [{"type": "output_text", "text": "已取消。"}]}
            else:
                item = (self.tool if "tools" in body else
                        {"type": "message", "content": [{"type": "output_text", "text": "温度设为23度。"}]})
            return httpx.Response(200, json={"id": "r", "model": "gpt-6.2-astra", "status": "completed",
                                             "usage": {"input_tokens": 19, "input_tokens_details": {"cached_tokens": 8},
                                                       "output_tokens": 6}, "output": [item]})

        for guard in (
            patch.dict(os.environ, {"OPENAI_API_KEY": "voice-only", "TEXT_BASE_URL": "https://text.example:9095/v1",
                                    "TEXT_API_KEY": "text-only", "LIVE_VOICE": "pearl"}, clear=True),
            patch.object(live_ws, "connect", Mock(return_value=self.upstream)),
            patch.object(httpx, "AsyncClient", side_effect=lambda **kw: original(
                transport=httpx.MockTransport(respond), **kw)),
            patch.object(live_ws.log_bus, "emit", AsyncMock()),
            patch.object(live_ws.log_bus, "record_usage"),
            patch("app.services.voice_actions.execute_plan", self.execute),
        ):
            guard.start()
            self.addCleanup(guard.stop)
        self.task = asyncio.create_task(live_ws.live_bridge(self.client))
        self.upstream.feed({"type": "session.started"})
        await eventually(lambda: any(e["type"] == "bridge.ready" for e in self.client.events))

    async def asyncTearDown(self):
        self.client.disconnect()
        await asyncio.wait_for(self.task, 1)

    def speak(self, words="把空调温度调整到23度", start=1000):
        self.upstream.feed({"type": "session.input_transcript.delta", "delta": words,
                            "start_ms": start, "end_ms": start + 1000})

    def delegate(self, tag="d1", offset=2300):
        self.upstream.feed({"type": "session.delegation.created", "offset_ms": offset,
                            "delegation": {"id": tag, "target": "client"}})

    def answers(self):
        return [e for e in self.upstream.sent if e["type"] == "session.commentary.append"]

    async def test_separate_credentials_and_usage_and_one_command_per_request(self):
        live_ws.connect.assert_called_once_with(
            "wss://api.openai.com/v1/live/sessions", additional_headers={"Authorization": "Bearer voice-only"},
            open_timeout=10, close_timeout=3)
        session = self.upstream.sent[0]["session"]
        self.assertEqual(session["delegation"], {"type": "client"})
        self.assertEqual(session["model"], "gpt-live-1.1")
        self.assertEqual(session["audio"]["output"]["voice"], "pearl")
        self.speak()
        self.delegate()
        self.delegate()
        await eventually(self.answers)
        self.assertEqual(self.execute.await_args.args[2], [("set_temps", {"driver_temp": 23, "passenger_temp": 23})])
        self.assertEqual(self.execute.await_count, 1)
        self.assertEqual(self.answers()[0]["delegation_id"], "d1")
        self.assertEqual(len(self.requests), 2)
        for request in self.requests:
            self.assertEqual(str(request.url), "https://text.example:9095/v1/responses")
            self.assertEqual(request.headers["authorization"], "Bearer text-only")
            self.assertNotIn(b"voice-only", request.content)
            self.assertEqual(json.loads(request.content)["model"], "gpt-6.2-astra")
        self.assertNotIn("tools", json.loads(self.requests[1].content))
        self.assertNotIn("text-only", str(self.upstream.sent))
        rows = [call.args[1] for call in live_ws.log_bus.record_usage.call_args_list]
        self.assertEqual([r["purpose"] for r in rows], ["live_tool", "live_response"])
        self.assertEqual(rows[0]["cached_tokens"], 8)
        self.assertEqual(rows[0]["tool"], "set_cabin_temperature")
        # A different user turn may legitimately reuse the gateway's call ID.
        self.delegate("d2", 6300)
        self.speak(start=5000)
        await eventually(lambda: len(self.answers()) == 2)
        self.assertEqual(self.execute.await_count, 2)

    async def test_delegation_before_first_transcript(self):
        self.delegate()
        self.speak()
        await eventually(self.answers)
        self.execute.assert_awaited_once()

    async def test_delegation_after_chat_waits_for_new_words(self):
        self.speak("讲个故事")
        self.upstream.feed({"type": "session.output_transcript.delta", "delta": "从前有座山。"})
        self.delegate(offset=6300)
        await eventually(lambda: any(e["type"] == "session.delegation.created" for e in self.client.events))
        self.assertFalse(self.requests)
        self.speak(start=5000)
        await eventually(self.answers)
        self.assertEqual(json.loads(self.requests[0].content)["input"][-1]["content"], "把空调温度调整到23度")
        self.execute.assert_awaited_once()

    async def test_late_decision_cannot_execute_after_new_turn(self):
        self.wait = asyncio.Event()
        self.speak()
        self.delegate()
        await eventually(lambda: self.requests)
        self.speak("取消", 5000)
        await eventually(lambda: any(e.get("delta") == "取消" for e in self.client.events))
        self.wait.set()
        self.delegate("d2", 6300)
        await eventually(self.answers)
        self.assertEqual([r["delegation_id"] for r in self.answers()], ["d2"])
        self.execute.assert_not_awaited()

    async def test_backend_error_never_calls_another_model(self):
        self.fail = 1
        self.speak()
        self.delegate()
        await eventually(self.answers)
        self.assertEqual(len(self.requests), 1)
        self.execute.assert_not_awaited()
        self.assertNotIn("secret-from-upstream", str(self.upstream.sent))
        self.assertIn("未执行", self.answers()[0]["content"])

    async def test_report_failure_does_not_repeat_command(self):
        self.fail = 2
        self.speak()
        self.delegate()
        await eventually(self.answers)
        self.execute.assert_awaited_once()
        self.assertEqual(len(self.requests), 2)
        self.assertIn("已调用", self.answers()[0]["content"])

    async def test_end_tool_stops_audio_without_narration(self):
        self.tool = function_call("close", "end_conversation", "{}")
        self.speak("没事了")
        self.delegate()
        await eventually(lambda: any(e["type"] == "bridge.conversation.end" for e in self.client.events))
        self.assertEqual(len(self.requests), 1)
        self.execute.assert_not_awaited()
        self.assertFalse(self.answers())


if __name__ == "__main__":
    unittest.main()
