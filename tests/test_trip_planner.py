"""Offline trip planning and one-shot Tesla submission; no actual endpoints."""
from __future__ import annotations

from copy import deepcopy
import json
import math
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.services import trip_planner as planner
from app.services.errors import ServiceError


REAL_CHOOSE = planner._choose
CONTEXT = "offline-trip-session"
RAW_SEND = "先去早餐店，再到咖啡店，最后去展馆，规划好发到车机"
REQUESTS = [{"query": "早餐", "position": "early"}, {"query": "咖啡", "position": "along"}]
TARGETS = [
    {"name": "展馆甲馆", "address": "示例城区甲路", "lat": 30.1, "lon": 120.1},
    {"name": "展馆乙馆", "address": "示例城区乙路", "lat": 30.2, "lon": 120.2},
]


def option(label, *, duration=1200, distance=12000, extra_s=200, extra_m=2000):
    offset = 0.01 if label == "甲" else 0.02
    return {"stops": [
        {"name": "早餐" + label + "店", "address": "示例早餐地址", "lat": 30 + offset, "lon": 120 + offset},
        {"name": "咖啡" + label + "店", "address": "示例咖啡地址", "lat": 30.05 + offset, "lon": 120.05 + offset},
    ], "duration_s": duration, "distance_m": distance, "extra_s": extra_s,
        "extra_m": extra_m, "progress": [0.1, 0.5]}


def options():
    return [option("甲"), option("乙", duration=1150, distance=11700, extra_s=150, extra_m=1700)]


def sent_points(selected=None, target=None):
    return [{key: point[key] for key in ("name", "lat", "lon")}
            for point in [*(selected or options()[1])["stops"], target or TARGETS[1]]]


class TripPlannerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        planner.nav._attempts.clear()
        self.addCleanup(planner.nav._attempts.clear)
        planner._pending.clear()
        planner.nav._sessions.clear()
        self.addCleanup(planner._pending.clear)
        self.addCleanup(planner.nav._sessions.clear)
        patches = {
            "location": patch.object(planner.tesla, "get_location_and_battery", AsyncMock(return_value={
                "lat": 30.0, "lon": 120.0, "data_source": "live"})),
            "search": patch.object(planner.baidu_map, "search_poi", AsyncMock(return_value={"pois": deepcopy(TARGETS)})),
            "build": patch.object(planner, "build_options", AsyncMock(return_value=options())),
            "choose": patch.object(planner, "_choose", AsyncMock(side_effect=[(1, True, "终点吻合"), (1, True, "顺路方案")])),
            "send": patch.object(planner.tesla, "start_navigation", AsyncMock(return_value={
                "ok": True, "sent": [{}, {}, {}]})),
            "log": patch.object(planner.log_bus, "emit", AsyncMock()),
            "network": patch("httpx.AsyncClient", side_effect=AssertionError("real network forbidden in trip tests")),
        }
        for name, patcher in patches.items():
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    async def plan(self, raw=RAW_SEND, *, send=True, context=CONTEXT):
        return await planner.plan_trip(raw, context, destination="展馆", stops=deepcopy(REQUESTS), send=send)

    async def test_chooses_real_destination_and_one_of_multiple_measured_routes(self):
        result = await self.plan()
        self.location.assert_awaited_once_with(for_baidu=True)
        self.search.assert_awaited_once_with("展馆", 30.0, 120.0, region=None, discover=True)
        self.build.assert_awaited_once_with((30.0, 120.0), TARGETS[1], REQUESTS, flexible_order=False)
        self.assertEqual(self.choose.await_count, 2)
        self.send.assert_awaited_once_with(sent_points())
        self.assertTrue(result["ok"])
        self.assertTrue(result["navigation_sent"])
        self.assertTrue(result["navigation_submitted"])
        self.assertEqual(result["accepted_count"], 3)
        self.assertEqual(result["itinerary"], ["早餐乙店", "咖啡乙店", "展馆乙馆"])
        self.assertEqual(result["duration_s"], 1150)
        self.assertEqual(result["extra_s"], 150)
        self.assertNotIn(CONTEXT, planner._pending)

    async def test_ranker_evidence_contains_real_names_but_no_coordinates(self):
        await self.plan(send=False)
        target_evidence = self.choose.await_args_list[0].args[1]
        route_evidence = self.choose.await_args_list[1].args[1]
        self.assertEqual(target_evidence["options"], [{"name": p["name"], "address": p["address"]} for p in TARGETS])
        self.assertEqual(route_evidence["end"]["name"], "展馆乙馆")
        self.assertEqual(len(route_evidence["options"]), 2)
        self.assertEqual(route_evidence["options"][1]["duration_s"], 1150)
        self.assertEqual(len(route_evidence["options"][1]["from_origin_m"]), 2)
        self.assertTrue(all(type(m) is int and m > 0 for m in route_evidence["options"][1]["from_origin_m"]))
        for evidence in (target_evidence, route_evidence):
            encoded = json.dumps(evidence, ensure_ascii=False)
            self.assertNotIn('"lat"', encoded)
            self.assertNotIn('"lon"', encoded)
            self.assertNotIn("data_source", encoded)
        self.send.assert_not_awaited()

    async def test_measured_routes_reference_complete_pool_in_visit_order_without_repeating_shops(self):
        first, second = options()
        first["stops"][0].update(tag="早点铺", address="示例早餐楼一层")
        second["stops"][0] = deepcopy(first["stops"][0])
        pools = [
            [dict(first["stops"][0], _progress=.1, _lateral=10)],
            [dict(item["stops"][1], _progress=.5, _lateral=20) for item in (first, second)],
        ]
        # A second business at the same entrance is still a distinct selectable POI.
        pools[0].insert(0, dict(pools[0][0], name="隔壁小店", address="示例早餐楼二层", tag="便利店"))
        second["stops"].reverse()
        second["progress"].reverse()
        measure = AsyncMock()
        self.build.return_value = planner.RouteOptions([first, second], pools, True, measure)
        result = await planner.plan_trip("去展馆途中买早餐和咖啡，顺序不限", CONTEXT, destination="展馆", stops=REQUESTS,
                                         flexible_order=True, send=True)
        evidence = self.choose.await_args.args[1]
        self.assertEqual([r["stop_ids"] for r in evidence["options"]], [[2, 3], [4, 2]])
        for route, original in zip(evidence["options"], (first, second)):
            self.assertEqual({k: v for k, v in route.items() if k != "stop_ids"},
                             {k: original[k] for k in ("duration_s", "distance_m", "extra_s", "extra_m")})
        candidates = evidence["stop_candidates"]
        self.assertEqual([(p["id"], p["group"]) for p in candidates], [(1, 1), (2, 1), (3, 2), (4, 2)])
        self.assertEqual(candidates[0]["name"], "隔壁小店")
        self.assertEqual(candidates[1]["tag"], "早点铺")
        self.assertEqual(candidates[1]["off_route_m"], 10)
        self.assertEqual(candidates[1]["progress"], .1)
        self.assertGreater(candidates[1]["from_origin_m"], 0)
        encoded = json.dumps(evidence, ensure_ascii=False)
        self.assertEqual(encoded.count("示例早餐楼一层"), 1)
        self.assertNotIn('"lat"', encoded)
        self.assertNotIn('"lon"', encoded)
        self.assertEqual(result["itinerary"], ["咖啡乙店", "早餐甲店", "展馆乙馆"])
        self.send.assert_awaited_once_with(sent_points(selected=second))
        measure.assert_not_awaited()

    async def test_incomplete_and_ambiguous_pools_keep_full_route_evidence(self):
        first, second = options()
        a, b = [dict(p, _progress=f, _lateral=5) for p, f in zip(first["stops"], first["progress"])]
        for pools in ([], [[a], []], [[a], [b, deepcopy(a)]]):
            with self.subTest(pool_sizes=list(map(len, pools))):
                self.choose.side_effect = [(1, False, "终点"), (0, False, "只看")]
                self.build.return_value = planner.RouteOptions([first, second], pools, True, AsyncMock())
                await self.plan(send=False)
                evidence = self.choose.await_args.args[1]
                self.assertEqual(len(evidence.get("stop_candidates", [])), sum(map(len, pools)))
                for route, original in zip(evidence["options"], (first, second)):
                    self.assertNotIn("stop_ids", route)
                    self.assertEqual(route["progress"], original["progress"])
                    self.assertEqual(route["stops"], [planner._place(p) for p in original["stops"]])
                    self.assertEqual(len(route["from_origin_m"]), 2)
        self.send.assert_not_awaited()

    async def test_fuzzy_locality_preserves_request_and_model_can_choose_second_record(self):
        from app.services import place_context
        places = [dict(TARGETS[0], name="张吴村"), dict(TARGETS[1], name="上吴村")]
        result = {"pois":places, "locality_confirmed":False,
                  "locality_evidence":"similar","region":"安吉县","coordinate_system":"gcj02ll"}
        with patch.object(place_context, "resolve", AsyncMock(side_effect=lambda p, *args:p)), \
             patch.object(place_context, "resolve_town", AsyncMock(side_effect=lambda p:p)), \
             patch.object(planner.local_places, "search", AsyncMock(return_value=result)):
            trip = await planner.plan_trip("途中买早餐和咖啡，最后去藏吴村", CONTEXT,
                                           destination="藏吴村", stops=REQUESTS, send=True)
        evidence = self.choose.await_args_list[0].args[1]
        self.assertEqual(evidence["destination"],"藏吴村")
        self.assertEqual(evidence["region"],"安吉县")
        self.assertEqual([p["name"] for p in evidence["options"]], ["张吴村","上吴村"])
        self.assertEqual(trip["itinerary"][-1],"上吴村")
        self.send.assert_awaited_once_with(sent_points(target=places[1]))
        self.search.assert_not_awaited()

    async def test_fifth_venue_is_visible_to_the_same_route_decision_and_has_measured_cost(self):
        first = [dict(s, _progress=0.1, _lateral=80) for s in [options()[0]["stops"][0]]]
        other = [dict(options()[0]["stops"][1], name=f"普通店{i}", _progress=.3, _lateral=10) for i in range(4)]
        special = dict(options()[1]["stops"][1], name="正确分店", _progress=.35, _lateral=95)
        extra = option("甲", duration=1432)
        extra["stops"][1] = special
        measure = AsyncMock(return_value=extra)
        self.build.return_value = planner.RouteOptions([option("甲")], [first, [*other, special]], False, measure)
        response = MagicMock()
        response.json.return_value = {"choices":[{"message":{"content":json.dumps({
            "index":-1,"stop_ids":[1,6],"send":True,"reason":"优先相符门店"})}}]}
        manager = MagicMock()
        client = manager.__aenter__.return_value
        client.post = AsyncMock(return_value=response)
        async def choose(task, evidence):
            if "stop_candidates" not in evidence:
                return (1,False,"终点")
            return await REAL_CHOOSE(task, evidence)
        self.choose.side_effect = choose
        with patch.dict("os.environ", {"OPENAI_API_KEY": "offline"}, clear=True), \
             patch("httpx.AsyncClient",return_value=manager):
            result = await self.plan(send=False)
        self.assertEqual(self.choose.await_count, 2)
        self.assertEqual(client.post.await_count, 1)
        candidate_data = self.choose.await_args.args[1]["stop_candidates"]
        self.assertEqual(candidate_data[-1]["name"], "正确分店")
        self.assertNotIn("lat", candidate_data[-1])
        self.assertIn("stop_ids", client.post.await_args.kwargs["json"]["response_format"]["json_schema"]["schema"]["required"])
        self.assertEqual(result["duration_s"], 1432)
        self.assertEqual(result["itinerary"], ["早餐甲店", "正确分店", "展馆乙馆"])
        measure.assert_awaited_once()
        self.send.assert_not_awaited()

    async def test_ambiguous_destination_keeps_all_demands_and_tag_without_partial_preview(self):
        self.search.return_value["pois"][0].update(name="财富中心站", tag="公交车站")
        self.choose.side_effect = planner.NoReliableMatch("不符合楼栋要求")
        result = await planner.plan_trip("先买咖啡再去财富中心6B", CONTEXT,
            destination="财富中心6B", region="安吉县", stops=[{"query":"咖啡","position":"early"}], send=True)
        self.search.assert_awaited_once_with("财富中心6B", 30.0, 120.0, region="安吉县", discover=True)
        self.assertEqual(result["requested_stops"], ["咖啡"])
        self.assertEqual(result["possible_destinations"][0]["tag"], "公交车站")
        self.assertFalse(result["navigation_submitted"])
        self.assertNotIn("lat", result["possible_destinations"][0])
        self.assertNotIn(CONTEXT, planner._pending)
        self.assertNotIn(CONTEXT, planner.nav._sessions)
        self.build.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_missing_stop_returns_only_the_unresolved_part_and_no_sendable_preview(self):
        self.build.side_effect = planner.StopSearchMiss(
            [{"query": "咖啡", "region": "安吉县"}], [{"query": "早餐", "name": "早餐甲店"}])
        result = await self.plan()
        self.assertEqual(result["destination_match"]["name"], "展馆乙馆")
        self.assertEqual(result["missing_stops"], [{"query":"咖啡", "region":"安吉县"}])
        self.assertEqual(result["available_stops"], [{"query":"早餐","name":"早餐甲店"}])
        self.assertEqual(result["requested_stops"], ["早餐", "咖啡"])
        self.assertFalse(result["navigation_submitted"])
        with self.assertRaises(ServiceError):
            await planner.send_planned_trip("发送刚才的路线", CONTEXT)
        self.send.assert_not_awaited()

    async def test_endpoint_or_route_clarification_does_not_drop_a_stop(self):
        self.choose.side_effect = [(1, True, "终点"), planner.NoReliableMatch("没有合适的路线")]
        result = await self.plan()
        self.assertEqual(len(result["routes_to_review"][0]), len(REQUESTS))
        self.assertNotIn("lat", result["routes_to_review"][0][0])
        self.assertNotIn(CONTEXT, planner._pending)
        self.search.return_value = {"pois":[]}
        result = await self.plan()
        self.assertEqual(result["possible_destinations"], [])
        self.assertEqual(result["requested_stops"], ["早餐", "咖啡"])
        self.send.assert_not_awaited()

    async def test_mixed_brands_are_presented_to_ai_without_sending_an_unselected_stop(self):
        self.build.return_value[0]["stops"][0].update(name="同名公交站", tag="公交车站")
        self.build.return_value[1]["stops"][0].update(name="Bakery", tag="早点铺")
        result = await self.plan()
        choices = self.choose.await_args.args[1]["options"]
        self.assertEqual([o["stops"][0]["tag"] for o in choices], ["公交车站", "早点铺"])
        self.assertNotIn("lat", choices[1]["stops"][0])
        self.assertTrue(result["navigation_sent"])
        self.assertEqual(self.send.await_args.args[0][0]["name"],"Bakery")
        self.assertEqual(self.choose.await_count, 2)

    async def test_send_false_previews_and_explicit_followup_consumes_once(self):
        preview = await self.plan(send=False)
        self.assertTrue(preview["ok"])
        self.assertTrue(preview["preview_only"])
        self.assertFalse(preview["navigation_sent"])
        self.assertIn(CONTEXT, planner._pending)
        self.send.assert_not_awaited()
        self.choose.side_effect = [(0, True, "明确发送刚才的路线")]
        sent = await planner.send_planned_trip("把这条路线发到车机", CONTEXT)
        evidence = self.choose.await_args.args[1]
        self.assertEqual(evidence["speech"], "把这条路线发到车机")
        self.assertEqual([opt["itinerary"] for opt in evidence["options"]], [preview["itinerary"]])
        self.assertTrue(sent["navigation_sent"])
        self.send.assert_awaited_once_with(sent_points())
        with self.assertRaises(ServiceError):
            await planner.send_planned_trip("把这条路线发到车机", CONTEXT)
        self.send.assert_awaited_once()

    async def test_live_preview_is_never_sent_even_when_route_is_usable(self):
        for raw in ("先规划这条路线，不要发到车机", "先预览，别发到车机", "如果发到车机会怎么走？",
                    "去展馆途经早餐店，先看看路线", "去展馆，先别自动发到车机", "只规划路线，等我确认",
                    "取消这次导航，不发了"):
            with self.subTest(raw=raw):
                self.choose.side_effect = [(1, True, "终点吻合"), (1, True, "顺路方案"), (0, False, "未授权发送")]
                result = await self.plan(raw, send=False)
                self.assertTrue(result["preview_only"])
                self.assertFalse(result["navigation_sent"])
                self.assertFalse(result["navigation_submitted"])
                with self.assertRaises(ServiceError):
                    await planner.send_planned_trip(raw, CONTEXT)
                self.assertEqual(self.choose.await_args.args[1]["speech"], raw)
                self.assertIn(CONTEXT, planner._pending)
        self.send.assert_not_awaited()

    async def test_interruption_during_followup_decision_never_submits_preview(self):
        await self.plan(send=False)
        self.choose.side_effect = [(0, True, "发送已预览的行程")]
        with self.assertRaises(ServiceError):
            await planner.send_planned_trip("发送刚才的路线", CONTEXT, still_current=lambda: False)
        self.send.assert_not_awaited()

    async def test_planning_request_defaults_to_submission_without_another_prompt(self):
        result = await self.plan("规划一条先早餐再咖啡、最后到展馆的路线")
        self.assertFalse(result["preview_only"])
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once_with(sent_points())

    async def test_detour_preference_does_not_cancel_navigation(self):
        result = await self.plan("去展馆，早饭和咖啡尽量不要绕路，帮我规划一下")
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once_with(sent_points())

    async def test_followup_provides_history_without_inheriting_permission_to_send(self):
        history = ("终点是甲市展馆，路上买早餐和咖啡，发给车机", "改成乙市的，咖啡在快到时再买")
        preferences = "咖啡到达前再买"
        result = await planner.plan_trip("这次先只看方案", CONTEXT, destination="展馆", stops=REQUESTS,
                                         region="乙市", preferences=preferences, send=False, place_history=history)
        for call in self.choose.await_args_list:
            self.assertEqual(call.args[1]["place_history"], history)
            self.assertEqual(call.args[1]["region"], "乙市")
            self.assertEqual(call.args[1]["preferences"], preferences)
            self.assertEqual(call.args[1]["speech"], "这次先只看方案")
        self.assertTrue(result["preview_only"])
        self.send.assert_not_awaited()

    async def test_unverified_destination_map_data_cannot_be_routed(self):
        for invalid in ({"ok":False}, {"coordinate_system":"wgs84"}):
            with self.subTest(invalid=invalid):
                self.search.return_value = {"pois":TARGETS, **invalid}
                with self.assertRaises(ServiceError):
                    await self.plan()
        self.build.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_flexible_route_keeps_actual_chosen_order_and_preview_does_not_send(self):
        measured = option("乙")
        measured["stops"].reverse()
        measured["progress"].reverse()
        self.build.return_value = [option("甲"), measured]
        self.choose.side_effect = [(1, False, "只看终点"), (1, False, "仅预览顺路方案")]
        result = await planner.plan_trip("我要去展馆，路上想买早餐和咖啡，给我看一下规划的路线", CONTEXT,
            destination="展馆", stops=deepcopy(REQUESTS), flexible_order=True, send=True)
        self.assertTrue(self.build.await_args.kwargs["flexible_order"])
        self.assertEqual(result["itinerary"], ["咖啡乙店", "早餐乙店", "展馆乙馆"])
        self.assertTrue(result["preview_only"])
        self.send.assert_not_awaited()

    async def test_only_final_route_decision_and_live_permission_control_dispatch(self):
        for destination_send, route_send in ((False, True), (True, False), (False, False)):
            with self.subTest(destination_send=destination_send, route_send=route_send):
                self.choose.side_effect = [(1, destination_send, "终点吻合"), (1, route_send, "顺路方案")]
                result = await self.plan()
                self.assertEqual(result["navigation_sent"], route_send)
        self.send.assert_awaited_once()

    async def test_partial_receipt_does_not_replay_an_accepted_prefix(self):
        self.send.return_value = {"ok": False, "sent": [{"accepted": True}]}
        result = await self.plan()
        self.assertFalse(result["ok"])
        self.assertTrue(result["navigation_submitted"])
        self.assertFalse(result["navigation_sent"])
        self.assertEqual(result["accepted_count"], 1)
        self.assertNotIn(CONTEXT, planner._pending)
        with self.assertRaises(ServiceError):
            await planner.send_planned_trip("把路线重新发到车机", CONTEXT)
        self.send.assert_awaited_once()

    async def test_success_flag_with_incomplete_receipts_is_not_full_success(self):
        self.send.return_value = {"ok": True, "sent": [{}, {}]}
        result = await self.plan()
        self.assertFalse(result["ok"])
        self.assertFalse(result["navigation_sent"])
        self.assertEqual(result["accepted_count"], 2)
        self.send.assert_awaited_once()

    async def test_unknown_outcome_is_consumed_before_io_and_never_retried(self):
        self.send.side_effect = TimeoutError("offline simulated timeout")
        result = await self.plan()
        self.assertFalse(result["ok"])
        self.assertTrue(result["navigation_submitted"])
        self.assertFalse(result["navigation_sent"])
        self.assertNotIn(CONTEXT, planner._pending)
        with self.assertRaises(ServiceError):
            await planner.send_planned_trip("把这条路线发到车机", CONTEXT)
        self.send.assert_awaited_once()

    async def test_submission_consumes_before_waiting_for_tesla(self):
        async def receipt(points):
            self.assertNotIn(CONTEXT, planner._pending)
            with self.assertRaises(ServiceError):
                await planner.send_planned_trip("把这条路线发到车机", CONTEXT)
            return {"ok": True, "sent": [{} for _ in points]}
        self.send.side_effect = receipt
        result = await self.plan()
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once()

    async def test_session_isolation_and_expiry_cannot_send_a_preview(self):
        await self.plan(send=False)
        with self.assertRaises(ServiceError):
            await planner.send_planned_trip("把这条路线发到车机", "other-session")
        created = planner._pending[CONTEXT].created
        with patch.object(planner.time, "monotonic", return_value=created + planner._TTL + 1):
            with self.assertRaises(ServiceError):
                await planner.send_planned_trip("把这条路线发到车机", CONTEXT)
        self.send.assert_not_awaited()

    async def test_no_realtime_vehicle_position_cannot_plan_or_send(self):
        self.location.return_value = {"lat": 30.0, "lon": 120.0, "data_source": "cached"}
        with self.assertRaises(ServiceError):
            await self.plan()
        self.search.assert_not_awaited()
        self.build.assert_not_awaited()
        self.choose.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_fake_or_administrative_destination_cannot_be_substituted(self):
        for target in (dict(TARGETS[0], lat=900), dict(TARGETS[0], lon=math.nan),
                       dict(TARGETS[0], kind="administrative_area")):
            with self.subTest(target=target):
                self.search.return_value = {"pois": [target]}
                with self.assertRaises(ServiceError):
                    await self.plan()
        self.build.assert_not_awaited()
        self.choose.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_unverifiable_route_points_and_missing_tasks_do_not_send(self):
        bad_options = []
        for mutate in (lambda item: item["stops"][0].update(lat=900),
                       lambda item: item["stops"][0].update(lon=math.nan),
                       lambda item: item["stops"][0].update(data_source="history"),
                       lambda item: item["stops"].pop(),
                       lambda item: item.update(duration_s=math.inf)):
            item = option("甲")
            mutate(item)
            bad_options.append(item)
        for item in bad_options:
            with self.subTest(item=item):
                self.choose.side_effect = [(1, True, "终点吻合")]
                self.build.return_value = [item]
                with self.assertRaises(ServiceError):
                    await self.plan()
                self.assertNotIn(CONTEXT, planner._pending)
        self.send.assert_not_awaited()

    async def test_duplicate_stop_or_stop_equal_to_destination_does_not_send(self):
        for duplicate in ("stop", "destination"):
            with self.subTest(duplicate=duplicate):
                item = option("甲")
                item["stops"][1] = deepcopy(item["stops"][0] if duplicate == "stop" else TARGETS[1])
                self.build.return_value = [item]
                self.choose.side_effect = [(1, True, "终点吻合"), (0, True, "顺路方案")]
                with self.assertRaises(ServiceError):
                    await self.plan()
                self.assertNotIn(CONTEXT, planner._pending)
        self.send.assert_not_awaited()

    async def test_failed_replacement_invalidates_previous_preview(self):
        await self.plan(send=False)
        self.build.side_effect = ServiceError("offline no actual road route")
        self.choose.side_effect = [(1, True, "终点吻合")]
        with self.assertRaises(ServiceError):
            await self.plan()
        with self.assertRaises(ServiceError):
            await planner.send_planned_trip("把这条路线发到车机", CONTEXT)
        self.send.assert_not_awaited()

    async def test_single_destination_semantic_result_controls_dispatch_without_keyword_parsing(self):
        client = MagicMock()
        response = MagicMock()
        client.post = AsyncMock(return_value=response)
        manager = MagicMock()
        manager.__aenter__ = AsyncMock(return_value=client)
        manager.__aexit__ = AsyncMock(return_value=False)
        cases = [
            ("我现在要去杭州的 Apple Store","start_navigation",False,True),
            ("杭州 Apple Store 在哪儿？","inquiry",False,False),
            ("别去了","cancel",False,False),
            ("先看看线路","preview",False,False),
            ("我还想途中买杯咖啡","start_navigation",True,False),
        ]
        with patch.dict("os.environ", {"OPENAI_API_KEY": "offline"}, clear=True), \
             patch("httpx.AsyncClient", return_value=manager):
            for raw, kind, via, allowed in cases:
                response.json.return_value = {"choices":[{"message":{"content":json.dumps({
                    "reason":"判断原话", "index":1, "send":kind=="start_navigation" and not via})}}]}
                choice = await REAL_CHOOSE("选店", {"mode":"navigate","speech":raw,
                    "options":[{"name":"Apple 杭州万象城"}]})
                self.assertEqual(choice, (0,allowed,"判断原话"))
                request = client.post.await_args.kwargs["json"]
                self.assertTrue(request["response_format"]["json_schema"]["strict"])
                self.assertEqual(json.loads(request["messages"][1]["content"])["speech"], raw)
        self.send.assert_not_awaited()

    async def test_model_invented_coordinates_are_ignored_in_favour_of_evidence_indices(self):
        responses = []
        for reason in ("终点吻合", "顺路方案"):
            response = MagicMock()
            response.json.return_value = {"choices": [{"message": {"content": json.dumps({
                "index": 2, "send": True, "reason": reason,
                "lat": 1.234, "lon": 2.345, "stops": [{"lat": 3.456, "lon": 4.567}],
            })}}]}
            responses.append(response)
        client = MagicMock()
        client.post = AsyncMock(side_effect=responses)
        manager = MagicMock()
        manager.__aenter__ = AsyncMock(return_value=client)
        manager.__aexit__ = AsyncMock(return_value=False)
        with patch.object(planner, "_choose", REAL_CHOOSE), \
             patch.dict("os.environ", {"OPENAI_API_KEY": "offline"}, clear=True), \
             patch("httpx.AsyncClient", return_value=manager):
            result = await self.plan()
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once_with(sent_points())
        self.assertEqual(client.post.await_count, 2)

    async def test_live_stops_and_regions_reach_map_without_reinterpretation(self):
        raw = "去甲市美术馆，出发在乙城买面包，快到了再买鲜花。"
        via = [{"query":"面包","position":"early","region":"乙城"}, {"query":"鲜花","position":"late"}]
        result = await planner.plan_trip(raw, CONTEXT, region="甲市", destination="美术馆", stops=via, send=True)
        self.search.assert_awaited_once_with("美术馆", 30.0, 120.0, region="甲市", discover=True)
        self.assertEqual(self.build.await_args.args[2], via)
        self.assertEqual(self.choose.await_args_list[0].args[1]["via"], via)
        self.assertEqual(self.choose.await_args_list[1].args[1]["speech"], raw)
        self.assertTrue(result["navigation_sent"])

    async def test_preference_is_supplied_by_live_not_inferred_from_category(self):
        from app.services.live_tools import validate_args
        for position, flexible in [("early",True), ("early",False), ("late",False), ("along",False)]:
            stops = [{"query":"饮料","position":position,"prefer_early":flexible}]
            params = dict(destination="展馆", stops=stops, send=False)
            validate_args("plan_trip", params)
            self.choose.side_effect = [(0,False,"终点"), (0,False,"查看")]
            self.build.return_value = [dict(options()[0], stops=options()[0]["stops"][:1])]
            await planner.plan_trip("沿途喝杯饮料，看看路线", CONTEXT, **params)
            self.assertEqual(self.build.await_args.args[2], stops)
        self.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
