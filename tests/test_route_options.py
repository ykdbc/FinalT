from __future__ import annotations

import asyncio
from copy import deepcopy
from itertools import permutations
import math
import unittest
from unittest.mock import AsyncMock, patch

from app.services import route_options as planner
from app.services.errors import ServiceError


ORIGIN = (30.0, 120.0)
DESTINATION = {"name": "终点", "address": "终点地址", "lat": 30.0, "lon": 120.2}
PROVIDER = "baidu_direction_v2"


def route(*, duration=1000, distance=20000, path=None, provider=PROVIDER):
    return {"duration_s": duration, "distance_m": distance,
            "path": path if path is not None else [ORIGIN, (30.0, 120.2)], "provider": provider}


def poi(name, lat=30.001, lon=120.08, address="真实地址", **extra):
    return {"name": name, "address": address, "lat": lat, "lon": lon, **extra}


def results(*pois):
    return {"ok": True, "coordinate_system": "gcj02ll", "pois": list(pois)}


class RouteOptionsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Every external boundary is mocked; these tests never use an AK or send
        # an HTTP request, a Tesla command, or a navigation request to a vehicle.
        self.drive_patch = patch.object(planner, "_driving_route", new_callable=AsyncMock)
        self.search_patch = patch.object(planner.baidu_map, "search_poi", new_callable=AsyncMock)
        self.drive = self.drive_patch.start()
        self.search = self.search_patch.start()
        self.addCleanup(self.drive_patch.stop)
        self.addCleanup(self.search_patch.stop)
        self.drive.side_effect = lambda origin, destination, via=None: route(duration=1000 + (len(via) * 100 if via else 0))
        self.search.return_value = results(poi("咖啡甲店"))

    async def build(self, requests=None, destination=None, *, flexible_order=False):
        return await planner.build_options(ORIGIN, destination or DESTINATION,
                                           requests if requests is not None else [{"query": "咖啡", "position": "along"}],
                                           flexible_order=flexible_order)

    async def test_reports_measured_cost_and_only_real_stops(self):
        destination = deepcopy(DESTINATION)
        requests = [{"query": "咖啡", "position": "along"}]
        original = deepcopy(requests)
        options = await self.build(requests, destination)
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0], {"stops": [poi("咖啡甲店")], "duration_s": 1100,
                                     "distance_m": 20000, "extra_s": 100, "extra_m": 0,
                                     "progress": [0.4]})
        self.assertEqual(requests, original)
        self.assertEqual(destination, DESTINATION)
        self.drive.assert_any_await(ORIGIN, (30.0, 120.2), via=[(30.001, 120.08)])
        self.assertEqual(self.search.await_args.kwargs["coord_type"], 2)
        self.assertTrue(self.search.await_args.kwargs["nearest"])

    async def test_fifth_branch_beyond_geometry_shortlist_is_available_and_measured_once(self):
        others = [poi(f"普通商店{i}", lat=30.0001, lon=120+i) for i in (.02, .07, .12, .17)]
        self.search.return_value = results(*others, poi("肯德基", lat=30.002, lon=120.075))
        routes = await self.build([{"query":"肯德基", "position":"along"}])
        self.assertEqual(len(routes), 4)
        self.assertNotIn("肯德基", [r["stops"][0]["name"] for r in routes])
        self.assertEqual(len(routes.places), 5)
        self.assertEqual(routes.places[4][1]["name"], "肯德基")
        count = self.drive.await_count
        option = await routes.measure_selection([5])
        self.assertEqual(option["stops"][0]["name"], "肯德基")
        self.assertEqual(self.drive.await_count, count+1)
        self.assertEqual(self.drive.await_args.kwargs["via"], [(30.002,120.075)])
        await routes.measure_selection([1])
        self.assertEqual(self.drive.await_count, count+1)
        self.drive.side_effect = ServiceError("无法算路")
        with self.assertRaises(ServiceError):
            await routes.measure_selection([5])

    async def test_same_entrance_can_reuse_cost_but_never_the_wrong_venue_name(self):
        self.search.return_value = results(poi("商场前门"), poi("书店"))
        routes = await self.build([{"query":"书店", "position":"along"}])
        self.assertEqual(len(routes.places), 2)
        self.drive.reset_mock()
        selected = await routes.measure_selection([2])
        self.assertEqual(selected["stops"][0]["name"], "书店")
        self.drive.assert_not_awaited()

    async def test_custom_order_must_cover_each_demand_exactly_once(self):
        self.search.side_effect = lambda query, *args, **kwargs: results(
            poi(query+"甲", lon=120.03 if query=="茶" else 120.12),
            poi(query+"乙", lon=120.05 if query=="茶" else 120.14))
        stops = [{"query":q, "position":"along"} for q in ("茶", "早餐")]
        ordered = await self.build(stops)
        self.drive.reset_mock()
        for ids in ((1,), (1, 2), (3, 1), (True, 4), (1, 8), (1, 1), (1, 4, 3)):
            with self.subTest(ids=ids), self.assertRaises(ServiceError):
                await ordered.measure_selection(ids)
        self.drive.assert_not_awaited()
        flexible = await self.build(stops, flexible_order=True)
        route = await flexible.measure_selection([3, 1])
        self.assertEqual([s["name"] for s in route["stops"]], ["早餐甲", "茶甲"])

    async def test_actual_duration_wins_over_geometric_closeness(self):
        near_road = poi("咖啡甲店", lat=30.001, lon=120.07)
        farther_road = poi("咖啡乙店", lat=30.006, lon=120.12)
        self.search.return_value = results(near_road, farther_road)
        def measure(origin, destination, via=None):
            return route(duration=1000 if not via else (1400 if via[0][1] < 120.1 else 1150),
                         distance=20000 if not via else (22000 if via[0][1] < 120.1 else 23000))
        self.drive.side_effect = measure
        options = await self.build()
        self.assertEqual(len(options), 2)
        self.assertEqual(options[0]["stops"][0]["name"], "咖啡乙店")
        self.assertEqual(options[0]["extra_s"], 150)
        self.assertEqual(options[0]["extra_m"], 3000)

    async def test_samples_road_arc_instead_of_origin_destination_line(self):
        curved_path = [(30.0, 120.0), (30.1, 120.0), (30.1, 120.1), (30.0, 120.1)]
        destination = dict(DESTINATION, lat=30.0, lon=120.1)
        self.drive.side_effect = lambda origin, destination, via=None: route(path=curved_path)
        self.search.return_value = results(poi("咖啡弯道店", lat=30.1, lon=120.05))
        options = await self.build(destination=destination)
        centres = [(call.args[1], call.args[2]) for call in self.search.await_args_list]
        self.assertTrue(any(centre[0] > 30.05 for centre in centres), centres)
        self.assertAlmostEqual(options[0]["progress"][0], 0.5, delta=0.001)
        self.assertEqual(options[0]["stops"][0]["lat"], 30.1)

    async def test_early_late_and_user_order_are_preserved(self):
        def search(query, lat, lon, **kwargs):
            if query == "早餐":
                return results(poi("早餐甲店", lon=120.04), poi("早餐末店", lon=120.18))
            return results(poi("咖啡首店", lon=120.02), poi("咖啡末店", lon=120.16))
        self.search.side_effect = search
        options = await self.build([{"query": "早餐", "position": "early"}, {"query": "咖啡", "position": "late"}])
        self.assertEqual([item["name"] for item in options[0]["stops"]], ["早餐甲店", "咖啡末店"])
        self.assertLessEqual(options[0]["progress"][0], 0.4)
        self.assertGreaterEqual(options[0]["progress"][1], 0.6)
        # User order is not silently reversed even when it involves backtracking.
        options = await self.build([{"query": "咖啡", "position": "late"}, {"query": "早餐", "position": "early"}])
        self.assertEqual([item["name"] for item in options[0]["stops"]], ["咖啡末店", "早餐甲店"])

    async def test_early_samples_origin_and_keeps_close_store_even_off_main_road(self):
        self.search.return_value = results(
            poi("咖啡近店", lat=30.002, lon=120.001),
            *(poi(f"咖啡{i}店", lat=30.0001, lon=120 + i / 1000) for i in (16, 25, 43, 66, 176)))
        options = await self.build([{"query":"咖啡", "position":"early"}])
        self.assertEqual(self.search.await_args_list[0].args[1:], ORIGIN)
        self.assertIn("咖啡近店", [opt["stops"][0]["name"] for opt in options])
        self.assertTrue(all(opt["progress"][0] <= 0.4 for opt in options))
        self.assertLessEqual(self.search.await_count, 4)

    async def test_late_samples_destination_and_excludes_departure(self):
        self.search.return_value = results(poi("咖啡近店", lon=120.005), poi("咖啡末店", lon=120.195))
        options = await self.build([{"query":"咖啡", "position":"late"}])
        self.assertEqual(self.search.await_args_list[0].args[1:], (30.0, 120.2))
        self.assertEqual([opt["stops"][0]["name"] for opt in options], ["咖啡末店"])

    async def test_deduplicates_overlapping_results_and_destination(self):
        self.search.return_value = results(poi("咖啡甲店"), poi("咖啡甲店", lat=30.00101),
                                           poi("终点", lat=30.0, lon=120.2),
                                           poi("咖啡甲店", lat=30.001, lon=120.08))
        options = await self.build()
        self.assertEqual(len(options), 1)
        self.assertEqual(self.drive.await_count, 2)
        self.assertEqual([item["name"] for item in options[0]["stops"]], ["咖啡甲店"])

    async def test_preserves_tags_and_alternate_names_for_route_model(self):
        self.search.return_value = results(poi("街角小店", tag="咖啡厅"), poi("其他品牌", lon=120.1))
        options = await self.build()
        self.assertEqual({o["stops"][0]["name"] for o in options}, {"街角小店", "其他品牌"})
        self.assertTrue(self.search.await_args.kwargs["discover"])

    async def test_search_radius_adapts_to_path_length_and_missing_coverage(self):
        self.search.side_effect = [results(), results(poi("咖啡甲店"))]
        await self.build()
        first, second = [call.kwargs["radius"] for call in self.search.await_args_list]
        self.assertGreater(second, first)
        self.assertLessEqual(second, 50000)
        self.search.reset_mock()
        self.search.side_effect = None
        self.search.return_value = results(poi("咖啡短途店", lon=120.005, lat=30.0001))
        self.drive.side_effect = lambda origin, destination, via=None: route(path=[ORIGIN, (30.0, 120.01)])
        await self.build(destination=dict(DESTINATION, lon=120.01))
        self.assertLess(self.search.await_args.kwargs["radius"], first)

    async def test_explicit_region_is_forwarded_once_and_path_filtered(self):
        self.search.return_value = results(poi("咖啡甲店"), poi("咖啡遥远店", lat=32.0, lon=121.0))
        options = await self.build([{"query": "咖啡", "position": "along", "region": "甲市"}])
        self.assertEqual(self.search.await_count, 1)
        self.assertEqual(self.search.await_args.kwargs["region"], "甲市")
        self.assertEqual(len(options), 1)

    async def test_supplementary_search_needs_semantic_evidence_for_alternate_name(self):
        self.search.side_effect = lambda query, *args, nearest, **kwargs: (
            results() if nearest else results(poi("肯德基(商场店)", tag="快餐厅"), poi("别的店", lon=120.1)))
        requests = [{"query":"KFC", "position":"along", "region":"乙市"}]
        options = await planner.build_options(ORIGIN, DESTINATION, requests)
        self.assertEqual([c.kwargs["nearest"] for c in self.search.await_args_list], [True, False])
        self.assertTrue(all(c.kwargs["region"] == "乙市" for c in self.search.await_args_list))
        points = {o["stops"][0]["name"]:o["stops"][0] for o in options}
        self.assertEqual(points["肯德基(商场店)"]["tag"],"快餐厅")

    async def test_inferred_early_can_use_first_later_stop_but_explicit_timing_never_relaxes(self):
        self.search.return_value = results(poi("咖啡中段店", lon=120.13))
        with self.assertRaises(planner.StopSearchMiss):
            await self.build([{"query":"咖啡", "position":"early"}])
        options = await self.build([{"query":"咖啡", "position":"early", "prefer_early":True}])
        self.assertEqual(options[0]["progress"], [0.65])
        self.assertLessEqual(self.search.await_count, 8)

    async def test_two_misses_are_reported_together_with_only_available_places(self):
        self.search.side_effect = lambda query, *args, **kwargs: (
            results(poi("早餐甲店")) if query == "早餐" else results())
        with self.assertRaises(planner.StopSearchMiss) as caught:
            await self.build([{"query":q, "position":"along"} for q in ("咖啡", "早餐", "鲜花")])
        self.assertEqual([s["query"] for s in caught.exception.misses], ["咖啡","鲜花"])
        self.assertEqual(caught.exception.available, [{"query":"早餐","name":"早餐甲店"}])
        self.drive.assert_awaited_once()

    async def test_no_alias_review_for_invalid_or_out_of_segment_points(self):
        self.search.return_value = results(poi("快餐甲店", lon=120.18), poi("快餐乙店", lon=math.nan),
                                           poi("区中心", kind="administrative_area"), poi("外地店", lat=35))
        with self.assertRaises(planner.StopSearchMiss):
            await planner.build_options(ORIGIN, DESTINATION, [{"query":"汉堡", "position":"early"}])
        self.drive.assert_awaited_once()

    async def test_rejects_empty_or_unverified_pois(self):
        for result in (results(), results(poi("咖啡店", lat=True)),
                       results(poi("咖啡店", lat=math.nan)),
                       {"pois": [poi("咖啡甲店")], "coordinate_system": "wgs84"}):
            with self.subTest(result=result):
                self.drive.reset_mock()
                self.search.side_effect = None
                self.search.return_value = result
                with self.assertRaises(ServiceError):
                    await self.build()
                self.assertEqual(self.drive.await_count, 1)

    async def test_no_map_or_route_failure_is_replaced_with_estimated_cost(self):
        self.search.side_effect = ServiceError("地图服务不可用")
        with self.assertRaises(ServiceError):
            await self.build()
        self.search.side_effect = None
        self.search.return_value = results(poi("咖啡甲店"))
        async def failing(origin, destination, via=None):
            if via:
                raise ServiceError("路线服务不可用")
            return route()
        self.drive.side_effect = failing
        with self.assertRaises(ServiceError):
            await self.build()

    async def test_filters_provider_mismatch_and_keeps_comparable_options(self):
        self.search.return_value = results(poi("咖啡甲店", lon=120.07), poi("咖啡乙店", lon=120.12))
        self.drive.side_effect = lambda origin, destination, via=None: route(
            provider="baidu_directionlite_v1" if via and via[0][1] < 120.1 else PROVIDER)
        options = await self.build()
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["stops"][0]["name"], "咖啡乙店")
        self.drive.side_effect = lambda origin, destination, via=None: route(provider="baidu_directionlite_v1" if via else PROVIDER)
        with self.assertRaisesRegex(ServiceError, "同来源"):
            await self.build()

    async def test_rejects_missing_or_bad_baseline_before_search(self):
        for invalid in (None, route(path=[]), route(path=[ORIGIN, ORIGIN]), route(duration=True),
                        route(distance=-1), route(provider="unknown"), route(path=[ORIGIN, (math.nan, 120.0)])):
            with self.subTest(invalid=invalid):
                self.search.reset_mock()
                self.drive.side_effect = None
                self.drive.return_value = invalid
                with self.assertRaises(ServiceError):
                    await self.build()
                self.search.assert_not_awaited()

    async def test_rejects_invalid_input_before_external_calls(self):
        cases = [((True, 120), DESTINATION, [{"query": "咖啡", "position": "along"}]),
                 (ORIGIN, {"name": "", "lat": 30.0, "lon": 120.2}, [{"query": "咖啡", "position": "along"}]),
                 (ORIGIN, DESTINATION, []),
                 (ORIGIN, DESTINATION, [{"query": "咖啡", "position": "along"}] * 4),
                 (ORIGIN, DESTINATION, [{"query": "", "position": "along"}]),
                 (ORIGIN, DESTINATION, [{"query": "咖啡", "position": []}]),
                 (ORIGIN, DESTINATION, [{"query": "咖啡", "position": "along", "region": 3}])]
        for origin, destination, stops in cases:
            with self.subTest(stops=stops):
                with self.assertRaises(ServiceError):
                    await planner.build_options(origin, destination, stops)
        self.drive.assert_not_awaited()
        self.search.assert_not_awaited()

    async def test_same_poi_cannot_satisfy_two_different_stop_requests(self):
        self.search.return_value = results(poi("咖啡店", tag="早餐"))
        with self.assertRaises(ServiceError):
            await self.build([{"query": "咖啡", "position": "along"}, {"query": "早餐", "position": "along"}])
        self.assertEqual(self.drive.await_count, 1)

    async def test_concurrency_and_request_budgets_are_bounded(self):
        active, peak = 0, 0
        async def delay():
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1
        async def search(query, lat, lon, **kwargs):
            await delay()
            category = {"A": 1, "B": 2, "C": 3}[query]
            return results(*(poi(query + str(i), lat=30 + category * 0.001, lon=120.15 + i * 0.01) for i in range(4)))
        async def drive(origin, destination, via=None):
            await delay()
            return route(path=[ORIGIN, (30, 120.4)], duration=1000 + (len(via) * 100 if via else 0))
        self.search.side_effect = search
        self.drive.side_effect = drive
        options = await self.build([{"query": q, "position": "along"} for q in ("A", "B", "C")],
                                   dict(DESTINATION, lon=120.4))
        self.assertLessEqual(peak, 3)
        self.assertEqual(peak, 3)
        self.assertLessEqual(self.search.await_count, 12)
        self.assertLessEqual(self.drive.await_count, 9)
        self.assertLessEqual(len(options), 8)
        self.assertGreater(len(options), 1)
        self.assertTrue(all([stop["name"][0] for stop in option["stops"]] == ["A", "B", "C"] for option in options))
        self.assertTrue(all(0 <= p <= 1 for option in options for p in option["progress"]))

    async def test_negative_measured_deltas_are_not_invented_or_clamped(self):
        self.drive.side_effect = lambda origin, destination, via=None: route(duration=900 if via else 1000,
                                                                          distance=19000 if via else 20000)
        options = await self.build()
        self.assertEqual((options[0]["extra_s"], options[0]["extra_m"]), (-100, -1000))

    async def test_flexible_two_stops_measures_same_stores_both_ways(self):
        stores = {"咖啡": poi("咖啡甲店", lon=120.04), "早餐": poi("早餐甲店", lon=120.15)}
        self.search.side_effect = lambda query, *args, **kwargs: results(stores[query])
        self.drive.side_effect = lambda origin, destination, via=None: route(
            duration=1000 if not via else (1300 if via[0][1] < via[1][1] else 1100))
        requests = [{"query": q, "position": "along"} for q in stores]
        original = deepcopy(requests)
        options = await self.build(requests, flexible_order=True)
        self.assertEqual(self.drive.await_count, 3)
        self.assertEqual([stop["name"] for stop in options[0]["stops"]], ["早餐甲店", "咖啡甲店"])
        self.assertEqual(options[0]["progress"], [0.75, 0.2])
        self.assertEqual(options[0]["extra_s"], 100)
        self.assertEqual([stop["name"] for stop in options[1]["stops"]], ["咖啡甲店", "早餐甲店"])
        self.assertEqual(options[1]["progress"], [0.2, 0.75])
        self.assertEqual(requests, original)

    async def test_flexible_two_stops_pairs_every_branch_comparison_with_reverse(self):
        def search(query, *args, **kwargs):
            return results(*(poi(f"{query}{i}店", lat=30.001 if query == "咖啡" else 30.002,
                                 lon=120.02 + i * 0.035) for i in range(4)))
        self.search.side_effect = search
        options = await self.build([{"query": q, "position": "along"} for q in ("咖啡", "早餐")],
                                   flexible_order=True)
        measured = [tuple(call.kwargs["via"]) for call in self.drive.await_args_list if call.kwargs.get("via")]
        self.assertEqual(len(measured), 8)
        self.assertEqual(len(set(measured)), 8)
        self.assertTrue(all(tuple(reversed(item)) in measured for item in measured))
        self.assertEqual(len(options), 8)
        self.assertEqual(self.drive.await_count, 9)

    async def test_flexible_three_stops_gives_all_orders_a_measured_chance_within_budget(self):
        active, peak = 0, 0
        async def drive(origin, destination, via=None):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1
            # A failure must not prevent a different permutation being tried.
            if via and tuple(round(point[0], 3) for point in via) == (30.001, 30.002, 30.003):
                raise ServiceError("路线服务暂时不可用")
            return route()
        self.drive.side_effect = drive
        self.search.side_effect = lambda query, *args, **kwargs: results(*(
            poi(f"{query}{i}店", lat=30 + {"A": 1, "B": 2, "C": 3}[query] * 0.001,
                lon=120.02 + i * 0.035) for i in range(4)))
        options = await self.build([{"query": q, "position": "along"} for q in ("A", "B", "C")],
                                   flexible_order=True)
        measured = [tuple(call.kwargs["via"]) for call in self.drive.await_args_list if call.kwargs.get("via")]
        orders = {tuple(round(point[0], 3) for point in via) for via in measured}
        self.assertEqual(orders, set(permutations((30.001, 30.002, 30.003))))
        self.assertEqual(len(measured), 8)
        self.assertEqual(len(set(measured)), 8)
        self.assertLessEqual(self.drive.await_count, 9)
        self.assertEqual(peak, 3)
        self.assertTrue(options)
        for option in options:
            self.assertEqual(option["progress"], [round((stop["lon"] - 120.0) / 0.2, 6)
                                                   for stop in option["stops"]])

    async def test_flexible_keeps_near_departure_early_branch_in_measured_comparisons(self):
        def search(query, *args, **kwargs):
            if query == "早餐":
                return results(poi("早餐近店", lat=30.002, lon=120.001), *(
                    poi(f"早餐{i}店", lat=30.0001, lon=120 + i / 1000) for i in (16, 25, 43, 66)))
            return results(*(poi(f"咖啡{i}店", lat=30.0001, lon=120.1 + i * 0.02) for i in range(4)))
        self.search.side_effect = search
        options = await self.build([{"query": "早餐", "position": "early"},
                                    {"query": "咖啡", "position": "along"}], flexible_order=True)
        close_options = [option for option in options if any(stop["name"] == "早餐近店" for stop in option["stops"])]
        self.assertGreaterEqual(len(close_options), 2)
        self.assertTrue(any(option["stops"][0]["name"] == "早餐近店" for option in close_options))
        self.assertTrue(any(option["stops"][1]["name"] == "早餐近店" for option in close_options))
        self.assertLessEqual(self.drive.await_count, 9)

    async def test_flexible_does_not_reuse_one_store_for_multiple_demands(self):
        self.search.return_value = results(poi("咖啡店", tag="早餐"))
        with self.assertRaises(ServiceError):
            await self.build([{"query": "咖啡", "position": "along"},
                              {"query": "早餐", "position": "along"}], flexible_order=True)
        self.assertEqual(self.drive.await_count, 1)

    async def test_flexible_conflicting_early_anchors_get_separate_real_measurements(self):
        # All three demands match the same nearest store. It cannot be visited
        # three times in one route; each demand instead gets an anchor-inclusive
        # alternative without losing the six distinct visiting orders.
        def search(query, *args, **kwargs):
            index = {"A": 1, "B": 2, "C": 3}[query]
            return results(poi("近起点共用店", lat=30.0005, lon=120.001, tag=query),
                           poi(query + "备选店", lat=30.001, lon=120.02 + index * 0.005))
        self.search.side_effect = search
        options = await self.build([{"query": query, "position": "early"} for query in ("A", "B", "C")],
                                   flexible_order=True)
        for query in ("A", "B", "C"):
            self.assertTrue(any("近起点共用店" in [stop["name"] for stop in option["stops"]]
                                and query + "备选店" not in [stop["name"] for stop in option["stops"]]
                                for option in options), query)
        self.assertEqual(len(options), 8)
        self.assertEqual(self.drive.await_count, 9)
        self.assertTrue(all(len({(stop["lat"], stop["lon"]) for stop in option["stops"]}) == 3
                            for option in options))

    async def test_flexible_identical_demands_do_not_repeat_the_same_coordinate_sequence(self):
        self.search.return_value = results(poi("咖啡甲店", lon=120.04), poi("咖啡乙店", lon=120.12))
        options = await self.build([{"query": "咖啡", "position": "along"}] * 2, flexible_order=True)
        measured = [tuple(call.kwargs["via"]) for call in self.drive.await_args_list if call.kwargs.get("via")]
        self.assertEqual(len(options), 2)
        self.assertEqual(len(measured), len(set(measured)))
        self.assertEqual(self.drive.await_count, 3)

    async def test_flexible_single_stop_does_not_duplicate_route(self):
        self.assertEqual(await self.build(flexible_order=True), await self.build())
        self.assertEqual(self.drive.await_count, 4)

    async def test_flexible_flag_must_be_a_boolean(self):
        for value in ("true", "false", 1, None):
            with self.subTest(value=value):
                with self.assertRaises(ServiceError):
                    await self.build(flexible_order=value)
        self.drive.assert_not_awaited()
        self.search.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
