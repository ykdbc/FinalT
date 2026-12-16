"""End-to-end delegated tool tests with the Tesla HTTP boundary mocked."""
import os
import time
import unittest
from unittest.mock import AsyncMock, patch
from app.services import tesla, voice_actions, navigation_session, baidu_map
from app.services.live_turns import LiveTurns, Turn
from app.services.live_tools import ROUTER_TOOLS
from app.services.errors import ServiceError


class DirectTools(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for mock in (patch.dict(os.environ, {"TESLA_VIN": "TESTVIN1234567890"}, clear=True),
                     patch.object(voice_actions.log_bus, "emit", AsyncMock()),
                     patch.object(tesla, "request_endpoint", AsyncMock(side_effect=AssertionError("no network")))):
            mock.start()
            self.addCleanup(mock.stop)
        self.session = LiveTurns(AsyncMock(), "direct-session")
        self.planner = AsyncMock(side_effect=AssertionError("unexpected second planner"))
        self.addCleanup(navigation_session.forget, "direct-session")

    async def call(self, text, name, same=False, **args):
        s = self.session
        if not same:
            s.current = Turn(s.current.number + 1, text=text, updated=time.monotonic())
        return await s.route(self.planner, "direct-session", name, "", s.current, tool_args=args)

    def test_schema_has_no_vin_url_or_coordinates(self):
        from app.api.live_ws import BACKEND_INSTRUCTIONS, CONVERSATION_INSTRUCTIONS
        visible = str(ROUTER_TOOLS) + BACKEND_INSTRUCTIONS + CONVERSATION_INSTRUCTIONS
        for specimen in ("星巴克", "瑞幸咖啡", "21.5", "23度", "24.5", "二十三度", "二十四度半"):
            self.assertNotIn(specimen, visible)
        names = [tool["name"] for tool in ROUTER_TOOLS]
        self.assertEqual(len(names), len(set(names)))
        for name in ("read_vehicle", "set_cabin_temperature", "navigate_place", "door_lock"):
            self.assertIn(name, names)
        for tool in ROUTER_TOOLS:
            self.assertFalse({"lat", "lon", "vin", "url", "path", "contextual"} &
                             set(tool["parameters"]["properties"]))

    async def test_model_to_signed_post_and_one_live_verification(self):
        tesla.request_endpoint.side_effect = [{"response": {"result": True}}, {"response": {"climate_state": {
            "inside_temp": 17.4, "driver_temp_setting": 23, "passenger_temp_setting": 23, "is_climate_on": False}}}]
        raw = "把车内空调给我设置成二十三度"
        with patch.object(voice_actions, "parse_control", side_effect=AssertionError("legacy templates disabled")):
            result = await self.call(raw, "set_cabin_temperature", driver_temp=23, passenger_temp=23)
        self.assertTrue(result["state_verified"])
        self.assertFalse(result["is_climate_on"])
        self.assertFalse(result.get("confirmation_required"))
        with self.assertRaises(ServiceError):
            await self.call(raw, "set_cabin_temperature", same=True, driver_temp=23, passenger_temp=23)
        first, second = tesla.request_endpoint.await_args_list
        self.assertEqual(first.args, ("POST", "/api/1/vehicles/TESTVIN1234567890/command/set_temps",
                                      {"driver_temp": 23, "passenger_temp": 23}))
        self.assertEqual(first.kwargs["transport"], "command_proxy")
        self.assertEqual(second.args[:2], ("GET", "/api/1/vehicles/TESTVIN1234567890/vehicle_data?endpoints=climate_state"))
        self.planner.assert_not_awaited()

    async def test_model_temperature_rejects_unknown_extra_schema_fields(self):
        for raw, extras in (("那设置成二十三度", {"contextual": True}),
                            ("空调调到23度", {"start_ac": True})):
            with self.subTest(raw=raw, extras=extras), self.assertRaises(ServiceError):
                await self.call(raw, "set_cabin_temperature", driver_temp=23, passenger_temp=23, **extras)
        tesla.request_endpoint.assert_not_awaited()

    async def test_elliptical_followup_executes_once_per_turn(self):
        with patch.object(voice_actions, "execute_plan", AsyncMock(return_value={"ok": True})) as execute:
            await self.call("那设置成二十三度", "set_cabin_temperature", driver_temp=23, passenger_temp=23)
            self.assertEqual(execute.await_args.args[2], [("set_temps", {"driver_temp": 23.0, "passenger_temp": 23.0})])
            with self.assertRaises(ServiceError):
                await self.call("那设置成二十三度", "set_cabin_temperature", same=True, driver_temp=23, passenger_temp=23)

    async def test_failed_control_has_no_automatic_retry_or_followup(self):
        tesla.request_endpoint.side_effect = [{"response": {"result": False, "reason": "rejected"}}]
        result = await self.call("空调调到23度", "set_cabin_temperature", driver_temp=23, passenger_temp=23)
        self.assertFalse(result["ok"])
        tesla.request_endpoint.assert_awaited_once()

    async def test_navigation_is_not_a_battery_read(self):
        raw = "呃,星巴克,你帮我规划一条线路,然后发到车机吧"
        with patch.object(voice_actions, "read_vehicle", AsyncMock(return_value={"ok": True})) as read:
            only_read = await self.call("导航途中现在还剩多少电", "read_vehicle", kind="battery")
            self.assertFalse(only_read.get("navigation_sent"))
            read.assert_awaited_once_with("battery")
            tesla.request_endpoint.assert_not_awaited()
        caller = AsyncMock(return_value={"lat": 30.2, "lon": 120.1})
        token = voice_actions.location_provider.set(caller)
        try:
            with patch.object(tesla, "get_location_and_battery", AsyncMock(return_value={
                    "data_source": "cached", "battery_level": 50})), \
                    patch.object(baidu_map, "search_poi", AsyncMock(return_value={"pois": [
                        {"name": "星巴克东店", "lat": 30.21, "lon": 120.12},
                        {"name": "星巴克西店", "lat": 30.22, "lon": 120.14}]})) as search, \
                    patch.object(tesla, "start_navigation", AsyncMock(return_value={"ok": True, "sent": [{}]})) as send:
                with patch("app.services.trip_planner._choose", AsyncMock(return_value=(0, False, "无可靠选择"))):
                    result = await self.call(raw, "navigate_place", mode="navigate", query="星巴克")
                self.assertFalse(result["requires_selection"])
                self.assertFalse(result["navigation_sent"])
                send.assert_not_awaited()
                caller.assert_awaited_once()
                self.assertEqual(search.await_args.kwargs["coord_type"], 1)
                with patch("app.services.trip_planner._choose", AsyncMock(return_value=(1, True, "明确选择第二家"))) as choose:
                    result = await self.call("导航到第二家", "navigate_place", mode="select", index=2)
                choose.assert_awaited_once()
                evidence = choose.await_args.args[1]
                self.assertEqual(evidence["speech"], "导航到第二家")
                self.assertEqual(evidence["requested_index"], 2)
                self.assertEqual(evidence["mode"], "select")
                self.assertTrue(result["navigation_sent"])
                send.assert_awaited_once_with([{"name": "星巴克西店", "lat": 30.22, "lon": 120.14}])
        finally:
            voice_actions.location_provider.reset(token)

    async def _check_city_destination(self, tool, args, *, followup=False):
        raw = "我现在要去杭州的 Apple Store"
        request = "帮我规划一下线路发送到车机"
        self.session.observe({"type":"session.input_transcript.delta", "delta":raw,
                              "start_ms":0, "end_ms":2600})
        if followup:
            # Live asked for an address before invoking any tool.
            self.session.observe({"type":"session.output_transcript.delta", "delta":"请告诉我具体地址"})
            self.session.observe({"type":"session.input_transcript.delta", "delta":request,
                                  "start_ms":7300, "end_ms":9500})
        tesla.request_endpoint.side_effect = [{"response":{"result":True, "reason":""}}]
        places = {"ok":True, "region":"杭州", "pois":[
            {"name":"Apple 杭州万象城", "address":"杭州市万象城", "lat":30.25, "lon":120.21},
            {"name":"手机维修店", "address":"杭州市示例路", "lat":30.29, "lon":120.32}]}
        with patch.object(baidu_map, "search_poi", AsyncMock(return_value=places)) as search, \
             patch.object(tesla, "get_location_and_battery", AsyncMock()) as location, \
             patch("app.services.trip_planner._choose", AsyncMock(return_value=(0, True, "符合"))) as choose:
            result = await self.call(request if followup else raw, tool, same=True, **args)
            self.assertTrue(result["navigation_sent"], result)
            self.assertEqual(result["destination"], "Apple 杭州万象城")
            search.assert_awaited_once_with("Apple Store", 0.0, 0.0, region="杭州", discover=True)
            choose.assert_awaited_once()
            if followup:
                self.assertEqual(choose.await_args.args[1]["previous_user_speech"], raw)
                self.assertEqual(choose.await_args.args[1]["speech"], request)
                again = await self.call(request, "navigate_place", mode="navigate",
                                        query="Apple Store", region="杭州")
                self.assertFalse(again["navigation_sent"])
                self.assertTrue(again["already_submitted"])
                self.assertEqual(choose.await_count, 2)
                self.assertEqual(choose.await_args.args[1]["last_navigation"]["receipt_status"], "accepted")
            location.assert_not_awaited()
        tesla.request_endpoint.assert_awaited_once_with(
            "POST", "/api/1/vehicles/TESTVIN1234567890/command/navigation_gps_request",
            {"lat":30.25, "lon":120.21, "order":1}, transport="rest", mutation=True)
        self.planner.assert_not_awaited()

    async def test_city_and_brand_are_enough_for_single_destination(self):
        await self._check_city_destination("navigate_place",
            {"query":"Apple Store", "region":"杭州", "mode":"navigate"})

    async def test_trip_without_stops_uses_single_destination(self):
        await self._check_city_destination("plan_trip",
            {"destination":"Apple Store", "region":"杭州", "stops":[], "send":True})

    async def test_omitted_stops_use_the_same_single_destination(self):
        await self._check_city_destination("plan_trip",
            {"destination":"Apple Store", "region":"杭州", "send":True})

    async def test_followup_after_address_question_uses_spoken_destination_once(self):
        await self._check_city_destination("navigate_place",
            {"query":"Apple Store", "region":"杭州", "mode":"navigate"}, followup=True)

    async def test_same_brand_in_new_city_does_not_reuse_previous_candidates(self):
        old = {"ok":True, "region":"南京", "pois":[
            {"name":"Apple 南京艾尚天地", "address":"南京市示例路", "lat":32.02, "lon":118.76}]}
        with patch.object(baidu_map, "search_poi", AsyncMock(side_effect=[
                old, {"ok":True, "region":"杭州", "pois":[]}])) as search, \
             patch("app.services.trip_planner._choose", AsyncMock(return_value=(0, True, "符合"))):
            first = await self.call("帮我搜南京的 Apple Store", "navigate_place",
                                    mode="search", query="Apple Store", region="南京")
            self.assertFalse(first["requires_selection"])
            next_city = await self.call("我现在要去杭州的 Apple Store", "navigate_place",
                                        mode="navigate", query="Apple Store", region="杭州")
            self.assertFalse(next_city["navigation_sent"])
            self.assertEqual(search.await_count, 2)
            search.assert_awaited_with("Apple Store", 0.0, 0.0, region="杭州", discover=True)
        tesla.request_endpoint.assert_not_awaited()

    async def test_trip_recovers_paused_request_and_rejects_a_stale_delegation(self):
        s = self.session
        s.place_history = ("上周去过西湖",)
        args = {"destination":"Apple Store", "region":"杭州", "send":True,
                "stops":[{"query":"星巴克","position":"along"},{"query":"KFC","position":"along"}]}
        parts = ("我现在想去杭州的 Apple Store，然后，", "还想在沿途去一家星巴克买杯咖啡，呃，",
                 "到 KF C 去买个汉堡，请帮我规划一下线路")
        for i, part in enumerate(parts):
            s.observe({"type":"session.input_transcript.delta", "delta":part,
                       "start_ms":i*3300,"end_ms":i*3300+2000})
            if i == 0:
                s.observe({"type":"session.delegation.created", "delegation":{"id":"old"}})
        with patch("app.services.trip_planner.plan_trip", AsyncMock(return_value={"ok":True})) as plan:
            with self.assertRaises(ServiceError):
                await s.route(self.planner, "direct-session", "plan_trip", "", s.delegations["old"], tool_args=args)
            plan.assert_not_awaited()
            await self.call(parts[-1], "plan_trip", same=True, **args)
            self.assertEqual(plan.await_args.args[0], "".join(parts))
            self.assertEqual(plan.await_args.kwargs["place_history"], ("上周去过西湖",))
            self.assertEqual(s.place_history, ("上周去过西湖", *parts[:-1]))
            current = plan.await_args.kwargs["still_current"]
            self.assertTrue(current())
            s.observe({"type":"session.input_transcript.delta", "delta":"改去别的地方"})
            self.assertFalse(current())

    async def test_trip_never_reuses_answered_handled_unrelated_or_old_requests(self):
        for boundary in ("answered","handled","other","expired"):
            s = self.session = LiveTurns(AsyncMock(), "direct-session")
            s.observe({"type":"session.input_transcript.delta","delta":"北京车站" if boundary=="other" else "上海机场",
                       "start_ms":0,"end_ms":2000})
            s.current.first_text = boundary=="answered"
            s.current.handled = boundary=="handled"
            raw = "在途中买面包，给我看一下路线"
            s.observe({"type":"session.input_transcript.delta","delta":raw,
                       "start_ms":15000 if boundary=="expired" else 3500,"end_ms":17000})
            with patch("app.services.trip_planner.plan_trip", AsyncMock(return_value={"ok":True})) as plan:
                await self.call(raw, "plan_trip", same=True, destination="上海机场",
                                stops=[{"query":"面包","position":"early"}], send=False)
                self.assertEqual(plan.await_args.args[0], raw)
                self.assertEqual(plan.await_args.kwargs["place_history"], s.place_history)

    async def test_window_control_allowed_in_compound_utterance_and_invalid_command_blocked(self):
        with self.assertRaises(ServiceError):
            await self.call("把车窗开一半", "window_control", command="half")
        with patch.object(voice_actions, "execute_plan", AsyncMock(return_value={"ok": True})) as execute:
            await self.call("导航去西湖，顺便把车窗通风打开", "window_control", command="vent")
        execute.assert_awaited_once()

    async def test_nearest_spoken_request_uses_live_device_and_one_verified_destination(self):
        token = voice_actions.location_provider.set(AsyncMock(return_value={"lat": 30.2, "lon": 120.1}))
        try:
            with patch.object(tesla, "get_location_and_battery", AsyncMock(return_value={"data_source":"cached"})), \
                    patch.object(baidu_map, "search_poi", AsyncMock(return_value={"pois": [
                        {"name": "星巴克东店", "lat": 30.21, "lon": 120.12, "distance_m": 650},
                        {"name": "星巴克西店", "lat": 30.22, "lon": 120.14, "distance_m": 510}]})) as search, \
                    patch.object(tesla, "start_navigation", AsyncMock(return_value={"ok": True, "sent": [{}]})) as send, \
                    patch("app.services.trip_planner._choose", AsyncMock(return_value=(1, True, "第二家最近"))) as choose:
                result = await self.call("导航到最近的星巴克", "navigate_place", mode="nearest", query="星巴克")
                choose.assert_awaited_once()
                evidence = choose.await_args.args[1]
                self.assertEqual(evidence["mode"], "nearest")
                self.assertEqual([p["distance_m"] for p in evidence["options"]], [650, 510])
                self.assertTrue(result["navigation_sent"])
                self.assertTrue(search.await_args.kwargs["nearest"])
                send.assert_awaited_once_with([{"name": "星巴克西店", "lat": 30.22, "lon": 120.14}])
        finally:
            voice_actions.location_provider.reset(token)
