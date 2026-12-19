"""Tests for multi-action single-utterance planning and execution."""
from __future__ import annotations

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from app.api import live_ws
from app.services.errors import ServiceError
from app.services.live_backend import Delegation, LiveBackend


class MultiActionTests(unittest.IsolatedAsyncioTestCase):
    async def test_decide_returns_multiple_calls_and_enforces_limit(self):
        calls = [
            {"type": "function_call", "status": "completed", "call_id": f"c{i}",
             "name": "set_cabin_temperature", "arguments": '{"driver_temp":25,"passenger_temp":25}'}
            for i in range(4)
        ]

        def handler(request):
            body = json.loads(request.content)
            self.assertTrue(body["parallel_tool_calls"])
            return httpx.Response(200, json={"status": "completed", "output": calls})

        backend = LiveBackend(("https://text.example/v1", "sk-text", "gpt-6.2-astra"))
        await backend.close()
        backend.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            got, answer = await backend.decide("del-1", "inst", [{"role": "user", "content": "multi"}])
            self.assertIsNone(answer)
            self.assertEqual(len(got), 4)

            too_many = calls + calls
            backend.http = httpx.AsyncClient(transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json={"status": "completed", "output": too_many})
            ))
            with self.assertRaises(ServiceError):
                await backend.decide("del-2", "inst", [{"role": "user", "content": "too many"}])
        finally:
            await backend.close()

    async def test_single_utterance_multi_stop_nav_and_climate_controls_all_execute(self):
        upstream = AsyncMock()
        client = AsyncMock(query_params={})
        bridge = live_ws._LiveBridge(client, upstream)
        bridge.ready = True
        bridge.trace = Mock()
        bridge.turns.observe({
            "type": "session.input_transcript.delta",
            "delta": "帮我导航到杭州西湖Apple Store，出发时就近买星巴克和KFC，把空调温度设定到25度，主驾驶座椅加热打开1档，副驾驶座椅加热打开两档",
            "start_ms": 0, "end_ms": 5000,
        })
        turn = bridge.turns.current

        calls = [
            {"type": "function_call", "call_id": "c1", "name": "plan_trip",
             "arguments": json.dumps({"destination": "西湖Apple Store", "region": "杭州",
                                      "stops": [{"query": "星巴克", "position": "early"},
                                                {"query": "KFC", "position": "early"}], "send": True})},
            {"type": "function_call", "call_id": "c2", "name": "set_cabin_temperature",
             "arguments": json.dumps({"driver_temp": 25, "passenger_temp": 25})},
            {"type": "function_call", "call_id": "c3", "name": "climate_set_seat_heater",
             "arguments": json.dumps({"seat": "front_left", "level": 1})},
            {"type": "function_call", "call_id": "c4", "name": "climate_set_seat_heater",
             "arguments": json.dumps({"seat": "front_right", "level": 2})},
        ]

        nav_started = asyncio.Event()
        control_saw_nav_in_flight = False
        invoked = []

        async def fake_route(dispatch, context_id, category, intent, t, *, tool_args=None, multi=False):
            nonlocal control_saw_nav_in_flight
            self.assertTrue(multi)
            invoked.append((category, tool_args))
            if category == "plan_trip":
                nav_started.set()
                await asyncio.sleep(0.03)
                return {"ok": True, "receipt_status": "accepted", "message": "已发送三站路线"}
            if nav_started.is_set():
                control_saw_nav_in_flight = True
            return {"ok": True, "category": category, "args": tool_args}

        bridge.external = Mock()
        bridge.external.decide = AsyncMock(return_value=(calls, None))
        bridge.external.report_batch = AsyncMock(return_value="空调25度，主驾1档副驾2档已开启。")
        bridge.external.report = AsyncMock(return_value="三站路线已发送。")

        with patch.object(bridge.turns, "route", side_effect=fake_route), \
                patch.object(live_ws, "TOOL_NAMES", live_ws.TOOL_NAMES | {"climate_set_seat_heater"}), \
                patch.object(live_ws, "DIRECT", {**live_ws.DIRECT, "climate_set_seat_heater": {}}):
            await bridge._delegate(Delegation("del-multi", turn))

        self.assertEqual(len(invoked), 4)
        self.assertTrue(control_saw_nav_in_flight, "navigation and vehicle controls should run concurrently")
        self.assertTrue(turn.handled)
        bridge.external.report_batch.assert_awaited_once()
        reported_entries = bridge.external.report_batch.await_args.args[2]
        self.assertEqual([name for name, _ in reported_entries],
                         ["set_cabin_temperature", "climate_set_seat_heater", "climate_set_seat_heater"])
        bridge.external.report.assert_awaited_once()
        self.assertEqual(bridge.external.report.await_args.args[2], "plan_trip")
        self.assertEqual(upstream.send.call_count, 2)
        p_fast = json.loads(upstream.send.call_args_list[0].args[0])
        p_slow = json.loads(upstream.send.call_args_list[1].args[0])
        self.assertEqual(p_fast["type"], "session.commentary.append")
        self.assertIn("主驾1档副驾2档", p_fast["content"])
        self.assertEqual(p_slow["type"], "session.commentary.append")
        self.assertIn("三站路线已发送", p_slow["content"])

    async def test_duplicate_action_in_same_batch_is_blocked(self):
        upstream = AsyncMock()
        client = AsyncMock(query_params={})
        bridge = live_ws._LiveBridge(client, upstream)
        bridge.ready = True
        bridge.turns.observe({"type": "session.input_transcript.delta", "delta": "把空调温度设定到25度", "start_ms": 0, "end_ms": 500})
        turn = bridge.turns.current
        dup_call = {"type": "function_call", "call_id": "c1", "name": "set_cabin_temperature",
                    "arguments": '{"driver_temp":25,"passenger_temp":25}'}
        dup_call2 = {**dup_call, "call_id": "c2"}
        with patch("app.services.voice_actions.execute_plan", AsyncMock(return_value={"ok": True})) as exec_plan:
            results = await bridge._run_batch([dup_call, dup_call2], turn, web_batch=False)
        self.assertTrue(results[0]["ok"])
        self.assertFalse(results[1]["ok"])
        self.assertIn("同一动作已在本轮执行", results[1]["error"])
        exec_plan.assert_awaited_once()

    async def test_real_route_allows_nav_temp_and_both_seat_heaters_without_regex_clash(self):
        upstream = AsyncMock()
        client = AsyncMock(query_params={})
        bridge = live_ws._LiveBridge(client, upstream)
        bridge.ready = True
        bridge.turns.observe({
            "type": "session.input_transcript.delta",
            "delta": "帮我导航到杭州西湖Apple Store，出发时就近买星巴克和KFC，把空调温度设定到25度，主驾驶座椅加热打开1档，副驾驶座椅加热打开两档，顺便车窗通风、音量调到5",
            "start_ms": 0, "end_ms": 6000,
        })
        turn = bridge.turns.current
        calls = [
            {"type": "function_call", "call_id": "c1", "name": "plan_trip",
             "arguments": json.dumps({"destination": "西湖Apple Store", "region": "杭州",
                                      "stops": [{"query": "星巴克", "position": "early"},
                                                {"query": "KFC", "position": "early"}], "send": True})},
            {"type": "function_call", "call_id": "c2", "name": "set_cabin_temperature",
             "arguments": json.dumps({"driver_temp": 25, "passenger_temp": 25})},
            {"type": "function_call", "call_id": "c3", "name": "window_control",
             "arguments": json.dumps({"command": "vent"})},
            {"type": "function_call", "call_id": "c4", "name": "adjust_volume",
             "arguments": json.dumps({"volume": 5})},
        ]
        with patch("app.services.trip_planner.plan_trip", AsyncMock(return_value={"ok": True})) as plan_trip, \
                patch("app.services.voice_actions.execute_plan", AsyncMock(return_value={"ok": True})) as exec_plan:
            results = await bridge._run_batch(calls, turn, web_batch=False)
        self.assertTrue(all(r["ok"] for r in results), results)
        plan_trip.assert_awaited_once()
        self.assertEqual(exec_plan.await_count, 3)
