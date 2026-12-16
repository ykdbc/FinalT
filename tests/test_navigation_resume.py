"""Test real Live tool dispatch and reconnects with all external services mocked."""
from __future__ import annotations

import asyncio
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from app.api import auth_routes, live_ws
from app.core.security import COOKIE_NAME
from app.services import baidu_map, live_memory, navigation_session as nav, tesla, trip_planner
from app.services.errors import ServiceError
from app.services.live_turns import LiveTurns, Turn


class ResumeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cookie = uuid4().hex
        self.places = [{"name":"迎春街", "lat":30.41, "lon":119.12},
                       {"name":"迎春公园", "lat":30.45, "lon":119.18}]
        self.search = AsyncMock(return_value={"pois": self.places, "region":"广德市"})
        self.choose = AsyncMock(return_value=(0, True, "本轮指定第一处"))
        self.command = AsyncMock(return_value={"ok":True, "response":{"result":True}})
        for mock in (patch.object(baidu_map, "search_poi", self.search),
                     patch.object(trip_planner, "_choose", self.choose),
                     patch.object(tesla, "call_command", self.command),
                     patch.object(nav.log_bus, "emit", AsyncMock()),
                     patch("httpx.AsyncClient", side_effect=AssertionError("offline"))):
            mock.start()
            self.addCleanup(mock.stop)
        self.connect()
        self.addCleanup(nav.forget, self.key)
        self.addCleanup(trip_planner.discard_trip, self.key)
        self.addCleanup(live_memory.forget, self.cookie)

    def connect(self):
        self.memory = live_memory.open_memory(self.cookie)
        self.key = self.memory.context_id
        self.socket = uuid4().hex
        self.live = LiveTurns(AsyncMock(), self.socket)
        self.live.resume(self.memory)

    async def call(self, text, name, **args):
        event = {"type":"session.input_transcript.delta", "delta":text}
        self.memory.observe(event)
        self.live.observe(event)
        return await self.live.route(AsyncMock(), self.socket, name, "", self.live.current, tool_args=args)

    async def first(self):
        return await self.call("帮我导航去广德市银春街", "navigate_place",
                               mode="navigate", query="迎春街", region="广德市")

    async def test_lost_receipt_disconnect_inquiry_then_one_explicit_resend(self):
        self.command.side_effect = [ServiceError("private upstream text"), {"ok":True}]
        first = await self.first()
        self.assertEqual(first["receipt_status"], "unknown")
        self.assertNotIn("private upstream text", str(first))
        self.assertNotIn("超时", str(first))
        old_key = self.key
        self.memory.detach()
        self.connect()
        self.assertEqual(self.key, old_key)
        self.assertEqual(self.live.current.number, 0)
        self.assertEqual(self.live.current.text, "")
        self.assertIn("银春街", self.live.previous_speech)
        self.assertIn("迎春街", nav.resume_notes(self.key))
        self.assertNotIn("119.12", nav.resume_notes(self.key))
        self.assertIn("unknown", nav.resume_notes(self.key))
        self.command.assert_awaited_once()
        status = await self.call("刚才发出去了吗", "last_navigation", action="status")
        self.assertEqual(status["destination"], "迎春街")
        self.assertEqual(status["receipt_status"], "unknown")
        self.assertFalse(status["navigation_submitted"])
        self.command.assert_awaited_once()
        sent = await self.call("再发一次", "last_navigation", action="resend")
        self.assertEqual(sent["receipt_status"], "accepted")
        self.assertTrue(sent["navigation_sent"])
        self.assertEqual(self.command.await_count, 2)
        self.assertEqual(self.command.await_args_list[0], self.command.await_args_list[1])
        with self.assertRaises(ServiceError):
            await self.live.route(AsyncMock(), self.socket, "last_navigation", "", self.live.current,
                                  tool_args={"action":"resend"})
        status = await self.call("这次呢", "last_navigation", action="status")
        self.assertEqual(status["receipt_status"], "accepted")
        self.assertFalse(status["navigation_sent"])
        self.assertEqual(self.command.await_count, 2)
        self.search.assert_awaited_once()

    async def test_new_choice_not_blocked_by_previous_unconfirmed_destination(self):
        self.command.side_effect = [TimeoutError(), {"ok":True}]
        await self.first()
        self.choose.return_value = (1, True, "改去公园", False)
        result = await self.call("我说的是迎春公园，改去公园", "navigate_place",
                                 query="迎春公园", region="广德市", mode="navigate")
        self.assertTrue(result["navigation_sent"])
        self.assertEqual(result["destination"], "迎春公园")
        self.assertEqual(self.command.await_args.args[1], {"lat":30.45,"lon":119.18,"order":1})
        self.assertEqual(self.command.await_count, 2)
        self.search.assert_awaited_once()

    async def test_model_can_recognize_same_destination_resend_via_general_tool(self):
        await self.first()
        self.choose.return_value = (0, True, "本轮明确重发", True)
        again = await self.call("重新给我发过去", "navigate_place",
                                query="迎春街", region="广德市", mode="navigate")
        self.assertTrue(again["resent"])
        self.assertTrue(again["navigation_sent"])
        self.assertEqual(self.command.await_count, 2)
        self.assertEqual(self.command.await_args_list[0], self.command.await_args_list[1])

    async def test_refresh_candidates_does_not_replay_unknown_or_accepted(self):
        await self.first()
        await self.call("查一下这条街", "navigate_place", query="迎春街", region="广德市", mode="search")
        self.assertEqual(self.search.await_count, 2)
        again = await self.call("沿用这个方案", "send_planned_trip")
        self.assertFalse(again["navigation_sent"])
        self.assertTrue(again["already_submitted"])
        self.command.assert_awaited_once()

    async def test_not_sent_and_rejected_do_not_lock_next_request(self):
        for failure in ("not_sent", "rejected"):
            nav.forget(self.key)
            with patch.object(tesla, "start_navigation", AsyncMock(side_effect=[
                {"ok":False, "sent":[], "failed_order":1, "failure_kind":failure,
                 "error":"raw service text", "http_status":403}, {"ok":True, "sent":[{}]}
            ])) as send:
                first = await self.first()
                self.assertEqual(first["receipt_status"], failure)
                self.assertEqual(first["navigation_submitted"], failure == "rejected")
                self.assertNotIn("raw service text", str(first))
                self.assertEqual(first["http_status"], 403)
                self.assertTrue((await self.first())["navigation_sent"])
                self.assertEqual(send.await_count, 2)

    async def test_cancellation_retains_received_prefix_and_does_not_replay(self):
        started = asyncio.Event()
        async def command(name, payload):
            if payload["order"] == 1:
                return {"ok":True}
            started.set()
            await asyncio.Future()
        self.command.side_effect = command
        route = tuple((p["name"], p["lat"], p["lon"]) for p in self.places)
        task = asyncio.create_task(nav._deliver(self.key, route))
        await asyncio.wait_for(started.wait(), 1)
        in_flight = await self.call("再发一次", "last_navigation", action="resend")
        self.assertEqual(in_flight["receipt_status"], "in_flight")
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.connect()
        result = await self.call("重发上条导航", "last_navigation", action="resend")
        self.assertEqual(result["receipt_status"], "unknown")
        self.assertEqual(result["accepted_count"], 1)
        self.assertEqual(result["failed_order"], 2)
        self.assertFalse(result["navigation_submitted"])
        self.assertEqual(self.command.await_count, 2)

    async def test_takeover_between_stops_does_not_issue_next_request(self):
        async def accept_first(name, payload):
            self.connect()
            return {"ok":True}
        self.command.side_effect = accept_first
        route = tuple((p["name"], p["lat"], p["lon"]) for p in self.places)
        trip = trip_planner.Trip(time.monotonic(), route, 60, 300, 0, "测试")
        trip_planner._pending[self.key] = trip
        result = await self.call("把路线发过去", "send_planned_trip")
        self.assertEqual(result["accepted_count"], 1)
        self.assertEqual(result["receipt_status"], "not_sent")
        self.assertEqual(result["failed_order"], 2)
        self.command.assert_awaited_once()

    async def test_new_preview_survives_overlap_with_previous_request(self):
        nav._attempts[self.key] = nav.Attempt((("旧路线", 30, 119),), time.monotonic())
        trip = trip_planner.Trip(time.monotonic(), (("新起点",30.8,119),("新终点",31,119)), 60, 300, 0, "测试")
        trip_planner._pending[self.key] = trip
        result = await trip_planner._submit_trip(self.key, trip)
        self.assertTrue(result["preview_only"])
        self.assertEqual(result["previous_navigation"]["destination"], "旧路线")
        self.assertEqual(result["itinerary"], ["新起点","新终点"])
        self.assertNotIn("destination", result)
        self.assertIs(trip_planner._pending[self.key], trip)
        self.command.assert_not_awaited()

    async def test_different_login_and_explicit_logout_forget_the_route(self):
        await self.first()
        other = live_memory.open_memory(None)
        self.assertEqual(nav.resume_notes(other.context_id), "")
        self.assertFalse((await nav.last_navigation(other.context_id, "status"))["ok"])
        request = SimpleNamespace(cookies={COOKIE_NAME:self.cookie}, headers={})
        await auth_routes.logout(request, Mock())
        self.assertFalse(self.memory.active())
        self.assertEqual(nav.resume_notes(self.key), "")
        self.connect()
        self.assertEqual(self.live.place_history, ())
        self.assertFalse((await self.call("再发", "last_navigation", action="resend"))["ok"])
        self.command.assert_awaited_once()

    async def test_old_connection_loses_authority_during_lookup(self):
        old = self.live
        async def delayed(*args, **kwargs):
            self.connect()
            return {"pois":self.places, "region":"广德市"}
        self.search.side_effect = delayed
        result = await self.first()
        self.assertFalse(result["navigation_sent"])
        self.assertFalse(old.active())
        self.assertNotIn(self.key, nav._sessions)
        self.command.assert_not_awaited()

    async def test_delayed_response_cannot_borrow_new_turn_after_delegation_eviction(self):
        bridge = live_ws._LiveBridge(Mock(), Mock(), self.memory)
        bridge.turns.current = old = Turn(1, "导航到甲地", updated=time.monotonic())
        def event(kind, **attrs):
            bridge.collect_response_event({"delegation_id":"first", "event":{"type":"response."+kind, **attrs}})
        event("created", response={"id":"first-response"})
        bridge.turns.current = Turn(2, "我改主意了", updated=time.monotonic())
        for n in range(35):
            bridge.turns.observe({"type":"session.delegation.created", "delegation":{"id":str(n)}})
        event("output_item.done", item={"type":"function_call","call_id":"1","name":"last_navigation",
                                        "arguments":json.dumps({"action":"resend"})})
        event("completed", response={"id":"first-response"})
        _, bound = bridge.batches.get_nowait()
        self.assertIs(bound, old)
        with self.assertRaises(ServiceError):
            await bridge.turns.route(AsyncMock(), self.socket, "last_navigation", "", bound,
                                     tool_args={"action":"resend"})
        self.command.assert_not_awaited()
