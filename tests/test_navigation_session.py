"""Server-side destination provenance. All map and Tesla calls are mocked."""
import unittest
import json
from unittest.mock import AsyncMock, patch

from app.services import baidu_map, navigation_session as navigation, router_engine, tesla
from app.services.errors import ServiceError

REAL_START_NAVIGATION = tesla.start_navigation


def map_result():
    return {"ok": True, "coordinate_system": "gcj02ll", "pois": [
        {"name": "咖啡店甲", "address": "杭州市地址甲", "lat": 30.11, "lon": 120.21},
        {"name": "咖啡店乙", "address": "杭州市地址乙", "lat": 30.12, "lon": 120.22},
    ]}


class NavigationSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        navigation._attempts.clear()
        navigation._sessions.clear()
        self.addCleanup(navigation._sessions.clear)
        self.addCleanup(navigation._attempts.clear)
        self.logging = patch.object(navigation.log_bus, "emit", AsyncMock())
        self.log = self.logging.start()
        self.addCleanup(self.logging.stop)
        self.maps = patch.object(baidu_map, "search_poi", AsyncMock(return_value=map_result()))
        self.search = self.maps.start()
        self.addCleanup(self.maps.stop)
        self.position = patch.object(tesla, "get_location_and_battery", AsyncMock(return_value={
            "lat": 30.0, "lon": 120.0, "data_source": "live"}))
        self.location = self.position.start()
        self.addCleanup(self.position.stop)
        self.sending = patch.object(tesla, "start_navigation", AsyncMock(side_effect=lambda points: {"ok": True, "sent": [{} for _ in points]}))
        self.send = self.sending.start()
        self.addCleanup(self.sending.stop)
        provider_context = patch.object(navigation, "location_provider")
        self.client_location = provider_context.start()
        self.client_location.get.return_value = None
        self.addCleanup(provider_context.stop)
        branch_choice = patch("app.services.trip_planner._choose", AsyncMock(return_value=(0, False, "候选尚未确认")))
        self.branch_choice = branch_choice.start()
        self.addCleanup(branch_choice.stop)
        network = patch("httpx.AsyncClient", side_effect=AssertionError("real network is forbidden in navigation tests"))
        network.start()
        self.addCleanup(network.stop)

    async def test_search_freezes_candidates_without_sending_or_exposing_coordinates(self):
        result = await router_engine.dispatch_category("navigation", "找杭州市咖啡", context_id="session")
        self.assertTrue(result["ok"])
        self.assertTrue(result["requires_selection"])
        points = result["executed"][0]["result"]["pois"]
        self.assertEqual(points[0]["name"], "咖啡店甲")
        self.assertTrue(points[0]["candidate_id"])
        self.assertNotIn("lat", points[0])
        self.assertNotIn("lon", points[0])
        self.send.assert_not_awaited()
        self.location.assert_not_awaited()

    async def test_ordinal_uses_frozen_coordinates_even_if_returned_names_are_modified(self):
        result = await router_engine.dispatch_category("navigation", "找附近咖啡", context_id="session")
        result["executed"][0]["result"]["pois"][0].update(name="伪造地点", lat=1, lon=2)
        selected = await router_engine.dispatch_category("navigation", "导航到第一家", context_id="session")
        self.assertTrue(selected["ok"])
        self.send.assert_awaited_once_with([{"name": "咖啡店甲", "lat": 30.11, "lon": 120.21}])

    async def test_exact_candidate_name_is_resolved_on_server(self):
        await navigation.route_navigation("navigation", "找杭州市咖啡", "session")
        result = await navigation.route_navigation("navigation", "导航到咖啡店乙", "session")
        self.assertTrue(result["ok"])
        self.send.assert_awaited_once_with([{"name": "咖啡店乙", "lat": 30.12, "lon": 120.22}])

    async def test_session_isolation_and_out_of_range_selection_do_not_send(self):
        await navigation.route_navigation("navigation", "找杭州市咖啡", "session")
        for context, intent in (("other-session", "导航到第一家"), ("session", "导航到第五家")):
            with self.subTest(context=context):
                result = await navigation.route_navigation("navigation", intent, context)
                self.assertFalse(result["ok"])
        self.send.assert_not_awaited()

    async def test_expired_candidates_require_a_new_search(self):
        await navigation.route_navigation("navigation", "找杭州市咖啡", "session")
        created = navigation._sessions["session"]["created"]
        with patch.object(navigation.time, "monotonic", return_value=created + navigation.CANDIDATE_TTL + 1):
            result = await navigation.route_navigation("navigation", "导航到第一家", "session")
        self.assertFalse(result["ok"])
        self.send.assert_not_awaited()

    async def test_duplicate_selection_does_not_replay_successful_navigation(self):
        await navigation.route_navigation("navigation", "找杭州市咖啡", "session")
        first = await navigation.route_navigation("navigation", "导航到第一家", "session")
        second = await navigation.route_navigation("navigation", "导航到第一家", "session")
        self.assertTrue(first["ok"])
        self.assertFalse(second["ok"])
        self.send.assert_awaited_once()

    async def test_timeout_does_not_allow_repeated_selection_to_replay(self):
        self.send.side_effect = ServiceError("Tesla 执行结果未知")
        await navigation.route_navigation("navigation", "找杭州市咖啡", "session")
        first = await navigation.route_navigation("navigation", "导航到第一家", "session")
        second = await navigation.route_navigation("navigation", "导航到第一家", "session")
        self.assertFalse(first["ok"])
        self.assertFalse(second["ok"])
        self.send.assert_awaited_once()

    async def test_failed_new_search_invalidates_previous_candidates(self):
        await navigation.route_navigation("navigation", "找杭州市咖啡", "session")
        self.search.side_effect = ServiceError("地图查询失败")
        search = await navigation.route_navigation("navigation", "找杭州市饭店", "session")
        selection = await navigation.route_navigation("navigation", "导航到第一家", "session")
        self.assertFalse(search["ok"])
        self.assertFalse(selection["ok"])
        self.send.assert_not_awaited()

    async def test_no_session_search_is_left_to_legacy_read_only_route(self):
        result = await navigation.route_navigation("navigation", "找杭州市咖啡", None)
        self.assertIsNone(result)
        self.search.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_offline_location_cannot_be_used_for_nearby_search(self):
        self.location.return_value = {"lat": None, "lon": None, "data_source": "cached", "battery_level": 53}
        result = await navigation.route_navigation("navigation", "找附近咖啡", "session")
        self.assertFalse(result["ok"])
        self.search.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_exact_named_axes_coordinates_are_parsed_from_the_original_request(self):
        result = await navigation.route_navigation("navigation", "导航到北纬31.23、东经121.47", "session")
        self.assertTrue(result["ok"])
        self.send.assert_awaited_once_with([{"name": "用户明确指定的坐标", "lat": 31.23, "lon": 121.47}])
        self.search.assert_not_awaited()

    async def test_chinese_spoken_coordinates_are_parsed_without_model_invention(self):
        result = await navigation.route_navigation("navigation", "导航到北纬三十一点二三、东经一百二十一点四七", "session")
        self.assertTrue(result["ok"])
        self.send.assert_awaited_once_with([{"name": "用户明确指定的坐标", "lat": 31.23, "lon": 121.47}])

    async def test_malformed_out_of_range_and_conflicting_coordinates_do_not_send_or_search(self):
        for intent in ("导航到北纬31.23", "导航到北纬91、东经121", "导航到北纬-31、东经121"):
            with self.subTest(intent=intent):
                result = await navigation.route_navigation("navigation", intent, "session")
                self.assertFalse(result["ok"])
        self.search.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_named_detailed_address_stays_in_its_explicit_city(self):
        result = await navigation.route_navigation("navigation", "导航到杭州市西湖区文三路100号", "session")
        self.assertTrue(result["ok"])
        self.assertTrue(result["requires_selection"])
        self.search.assert_awaited_once_with("杭州市西湖区文三路100号", 0.0, 0.0)
        self.location.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_short_station_name_is_not_mistaken_for_city_centre(self):
        result = await navigation.route_navigation("navigation", "导航到上海虹桥站", "session")
        self.assertTrue(result["ok"])
        self.search.assert_awaited_once_with("上海市虹桥站", 0.0, 0.0)
        self.location.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_food_and_shop_names_do_not_silently_move_the_search_to_another_city(self):
        for subject in ("北京烤鸭", "重庆小面", "上海人家"):
            with self.subTest(subject=subject):
                self.search.reset_mock()
                result = await navigation.route_navigation("navigation", "找" + subject, "session")
                self.assertTrue(result["ok"])
                self.search.assert_awaited_once_with(subject, 30.0, 120.0)

    async def test_multiple_frozen_points_keep_explicit_order(self):
        await navigation.route_navigation("navigation", "找杭州市咖啡", "session")
        result = await navigation.route_navigation("navigation", "先去第二家再去第一家", "session")
        self.assertTrue(result["ok"])
        self.send.assert_awaited_once_with([
            {"name": "咖啡店乙", "lat": 30.12, "lon": 120.22},
            {"name": "咖啡店甲", "lat": 30.11, "lon": 120.21},
        ])

    async def test_duplicate_waypoint_selection_is_not_submitted(self):
        await navigation.route_navigation("navigation", "找杭州市咖啡", "session")
        result = await navigation.route_navigation("navigation", "先去第一家再去第一家", "session")
        self.assertFalse(result["ok"])
        self.send.assert_not_awaited()

    async def test_supercharger_selection_uses_tesla_coordinates_and_keeps_availability(self):
        with patch.object(tesla, "get_nearby_superchargers", AsyncMock(return_value={"superchargers": [
            {"name": "真实超充站", "lat": 30.5, "lon": 120.6, "available_stalls": 4, "total_stalls": 12}
        ]})) as stations:
            lookup = await navigation.route_navigation("navigation", "找附近超充", "session")
        self.assertTrue(lookup["ok"])
        self.assertEqual(lookup["executed"][0]["result"]["pois"][0]["available_stalls"], 4)
        selected = await navigation.route_navigation("navigation", "导航到第一座超充站", "session")
        self.assertTrue(selected["ok"])
        stations.assert_awaited_once()
        self.location.assert_not_awaited()
        self.search.assert_not_awaited()
        self.send.assert_awaited_once_with([{"name": "真实超充站", "lat": 30.5, "lon": 120.6}])


    def mock_branches(self, *names, distances=None, address="南京市示例地址"):
        self.search.return_value = {"ok": True, "coordinate_system": "gcj02ll", "pois": [
            {"name": name, "address": address, "lat": 30.11 + index * .01, "lon": 120.21 + index * .01,
             **({"distance_m": distances[index]} if distances else {})}
            for index, name in enumerate(names)
        ]}

    async def test_actual_shop_first_planning_phrase_reaches_navigation_without_model_fallback(self):
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        result = await router_engine.dispatch_category("navigation", "呃,星巴克,你帮我规划一条线路,然后发到车机吧", "session")
        self.assertTrue(result["ok"])
        self.assertTrue(result["requires_selection"])
        self.assertFalse(result["navigation_sent"])
        self.assertIn("尚未发送", result["message"])
        self.search.assert_awaited_once_with("星巴克", 30.0, 120.0)
        self.send.assert_not_awaited()

    async def test_real_phrase_retries_position_with_current_device_only_when_sending_requested(self):
        self.location.return_value = {"data_source": "cached", "lat": 1, "lon": 2, "battery_level": 50}
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        provider = AsyncMock(return_value={"lat": 30.123456, "lon": 120.987654})
        self.client_location.get.return_value = provider
        result = await navigation.route_navigation("navigation", "呃，星巴克，你帮我规划一条线路，然后发到车机吧", "session")
        provider.assert_awaited_once_with()
        self.search.assert_awaited_once_with("星巴克", 30.123456, 120.987654, coord_type=1)
        self.assertTrue(result["requires_selection"])
        self.assertEqual(result["origin_source"], "current_device")
        self.assertFalse(result["navigation_sent"])
        self.assertNotIn("30.123456", str(result))
        self.assertNotIn("120.987654", str(result))
        self.assertNotIn("30.123456", str(self.log.await_args_list))
        self.send.assert_not_awaited()

    async def test_old_search_failure_then_current_send_request_can_use_device(self):
        self.location.return_value = {"data_source": "cached", "lat": None, "lon": None}
        first = await navigation.route_navigation("navigation", "找附近星巴克", "session")
        self.assertFalse(first["ok"])
        self.mock_branches("星巴克(甲店)")
        self.client_location.get.return_value = AsyncMock(return_value={"lat": 30.3, "lon": 120.4})
        result = await navigation.route_navigation("navigation", "星巴克你帮我规划一条线路然后发到车机吧", "session")
        self.assertTrue(result["requires_selection"], "one inexact branch still needs selection")
        self.assertFalse(result["navigation_sent"])
        self.search.assert_awaited_once_with("星巴克", 30.3, 120.4, coord_type=1)

    async def test_unique_exact_frozen_branch_can_be_sent_from_natural_planning_phrase(self):
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        await navigation.route_navigation("navigation", "找南京市星巴克", "session")
        self.location.reset_mock(); self.search.reset_mock()
        result = await navigation.route_navigation("navigation", "星巴克(乙店)，你帮我规划一条线路，然后发到车机吧", "session")
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once_with([{"name": "星巴克(乙店)", "lat": 30.12, "lon": 120.22}])
        self.location.assert_not_awaited(); self.search.assert_not_awaited()

    async def test_multiple_same_named_branches_never_pick_one(self):
        self.mock_branches("星巴克", "星巴克")
        await navigation.route_navigation("navigation", "找南京市星巴克", "session")
        result = await navigation.route_navigation("navigation", "星巴克规划一条线路然后发到车机", "session")
        self.assertTrue(result["requires_selection"])
        self.assertEqual(len(result["executed"][0]["result"]["pois"]), 2)
        self.send.assert_not_awaited()

    async def test_exact_brand_label_does_not_hide_other_branches(self):
        self.mock_branches("星巴克", "星巴克(甲店)")
        result = await navigation.route_navigation("navigation", "把星巴克发到车机", "session")
        self.assertTrue(result["requires_selection"])
        self.assertFalse(result["navigation_sent"])
        self.send.assert_not_awaited()

    async def test_single_inexact_branch_is_not_treated_as_unique_accurate_match(self):
        self.mock_branches("星巴克(甲店)")
        result = await navigation.route_navigation("navigation", "星巴克你帮我规划一条路线然后发到车机", "session")
        self.assertTrue(result["requires_selection"])
        self.send.assert_not_awaited()

    async def test_single_exact_search_result_can_submit_when_user_explicitly_requests_send(self):
        self.mock_branches("星巴克(甲店)")
        result = await navigation.route_navigation("navigation", "把星巴克(甲店)发到车机", "session")
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once()

    async def test_named_city_branch_can_search_without_vehicle_or_device_location(self):
        self.mock_branches("星巴克(甲店)")
        result = await navigation.route_navigation("navigation", "帮我规划一条到南京市星巴克(甲店)的路线然后发到车机", "session")
        self.assertTrue(result["navigation_sent"])
        self.search.assert_awaited_once_with("南京市星巴克(甲店)", 0.0, 0.0)
        self.location.assert_not_awaited()

    async def test_explicit_second_branch_is_selected_from_current_candidates(self):
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        await navigation.route_navigation("navigation", "找南京市星巴克", "session")
        result = await navigation.route_navigation("navigation", "星巴克第二家你帮我规划一条线路然后发到车机吧", "session")
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once_with([{"name": "星巴克(乙店)", "lat": 30.12, "lon": 120.22}])

    async def test_explicit_ordinal_without_previous_candidates_searches_then_selects(self):
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        result = await navigation.route_navigation("navigation", "把第二家星巴克发到车机", "session")
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once_with([{"name": "星巴克(乙店)", "lat": 30.12, "lon": 120.22}])

    async def test_explicit_nearest_uses_distance_not_rating_order(self):
        self.mock_branches("星巴克(评分高店)", "星巴克(最近店)", distances=[900, 150])
        result = await navigation.route_navigation("navigation", "导航到最近的星巴克然后发到车机", "session")
        self.assertTrue(result["navigation_sent"])
        self.search.assert_awaited_once_with("星巴克", 30.0, 120.0, nearest=True)
        self.send.assert_awaited_once_with([{"name": "星巴克(最近店)", "lat": 30.12, "lon": 120.22}])

    async def test_nearest_with_device_source_passes_both_input_coordinate_type_and_distance_sort(self):
        self.location.side_effect = ServiceError("vehicle offline")
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)", distances=[150, 400])
        self.client_location.get.return_value = AsyncMock(return_value={"lat": 30.3, "lon": 120.4})
        result = await navigation.route_navigation("navigation", "把最近一家星巴克发到车机", "session")
        self.assertTrue(result["navigation_sent"])
        self.search.assert_awaited_once_with("星巴克", 30.3, 120.4, coord_type=1, nearest=True)

    async def test_equal_or_unknown_distance_never_guesses_nearest(self):
        for distances in ([100, 100], [100, None]):
            with self.subTest(distances=distances):
                self.mock_branches("星巴克(甲店)", "星巴克(乙店)", distances=distances)
                result = await navigation.route_navigation("navigation", "把最近的星巴克发到车机", "session")
                self.assertTrue(result["requires_selection"])
                self.assertFalse(result["navigation_sent"])
                self.send.assert_not_awaited()

    async def test_device_location_requires_explicit_send_and_never_uses_historical_or_invalid_coordinates(self):
        self.location.return_value = {"data_source": "cached", "lat": 30.0, "lon": 120.0}
        provider = AsyncMock(return_value={"lat": 30.1, "lon": 120.1})
        self.client_location.get.return_value = provider
        plain_search = await navigation.route_navigation("navigation", "找附近星巴克", "session")
        self.assertFalse(plain_search["ok"])
        provider.assert_not_awaited()
        for point in (None, {"lat": 30.1, "lon": 120.1, "data_source": "cached"},
                      {"lat": 30.1, "lon": 120.1, "timestamp": 1}, {"lat": float("nan"), "lon": 120},
                      {"lat": True, "lon": 120}, {"lat": 91, "lon": 120}):
            with self.subTest(point=point):
                provider.return_value = point
                result = await navigation.route_navigation("navigation", "把星巴克发到车机", "session")
                self.assertFalse(result["ok"])
                self.assertFalse(result["navigation_sent"])
        self.search.assert_not_awaited(); self.send.assert_not_awaited()

    async def test_negated_conditional_and_question_requests_never_obtain_device_location_or_send(self):
        provider = AsyncMock(return_value={"lat": 30.1, "lon": 120.1})
        self.client_location.get.return_value = provider
        for phrase in ("不要把星巴克发到车机", "如果去星巴克就规划路线发到车机", "能不能把星巴克发到车机？"):
            with self.subTest(phrase=phrase):
                result = await navigation.route_navigation("navigation", phrase, "session")
                self.assertFalse(result["ok"])
                self.assertFalse(result["navigation_sent"])
        provider.assert_not_awaited(); self.search.assert_not_awaited(); self.send.assert_not_awaited()

    async def test_no_destination_planning_request_fails_without_model_read_or_false_success(self):
        result = await router_engine.dispatch_category("navigation", "你帮我规划一条线路然后发到车机", "session")
        self.assertFalse(result["ok"])
        self.assertFalse(result["navigation_sent"])
        self.search.assert_not_awaited(); self.location.assert_not_awaited(); self.send.assert_not_awaited()

    async def test_new_planning_send_is_not_replayed_after_accepted_or_unknown_result(self):
        self.mock_branches("星巴克(甲店)")
        first = await navigation.route_navigation("navigation", "把星巴克(甲店)发到车机", "session")
        self.assertTrue(first["navigation_sent"])
        again = await navigation.route_navigation("navigation", "把星巴克(甲店)发到车机", "session")
        self.assertFalse(again["ok"])
        self.send.assert_awaited_once()
        navigation._attempts.clear()
        navigation._sessions.clear(); self.send.reset_mock(); self.send.side_effect = ServiceError("unknown timeout")
        first = await navigation.route_navigation("navigation", "把星巴克(甲店)发到车机", "session")
        self.assertFalse(first["ok"])
        self.assertTrue(first["navigation_submitted"])
        again = await navigation.route_navigation("navigation", "把星巴克(甲店)发到车机", "session")
        self.assertFalse(again["ok"])
        self.send.assert_awaited_once()

    async def test_existing_tesla_adapter_receives_only_documented_gps_parameters_in_order(self):
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        await navigation.route_navigation("navigation", "找南京市星巴克", "session")
        self.send.side_effect = REAL_START_NAVIGATION
        command = AsyncMock(return_value={"ok": True, "response": {"result": True}})
        with patch.object(tesla, "call_command", command):
            result = await navigation.route_navigation("navigation", "先去第二家再去第一家", "session")
        self.assertTrue(result["navigation_sent"])
        self.assertEqual([item.args for item in command.await_args_list], [
            ("navigation_gps_request", {"lat": 30.12, "lon": 120.22, "order": 1}),
            ("navigation_gps_request", {"lat": 30.11, "lon": 120.21, "order": 2}),
        ])

    def test_navigation_classification_hint_is_explicit_and_excludes_weather_and_generic_go(self):
        for phrase in ("呃,星巴克,你帮我规划一条线路,然后发到车机吧", "规划一条到咖啡店的路线", "把星巴克发到车机", "选择第一家", "先去第二家再去第一家", "导航到广州南站"):
            self.assertTrue(navigation.is_navigation_request(phrase), phrase)
        for phrase in ("去上班", "去吃饭", "我想去看看", "查询天气", "规划今天的天气查询线路", "查询车辆电量", None):
            self.assertFalse(navigation.is_navigation_request(phrase), phrase)


    async def test_ai_structured_navigation_does_not_depend_on_legacy_sentence_templates(self):
        self.branch_choice.return_value = (0, True, "用户要求前往第一项")
        self.mock_branches("星巴克(甲店)")
        with patch.object(navigation, "_normalize_request", side_effect=AssertionError("AI path must not synthesize a request")):
            result = await navigation.route_ai_navigation("星巴克(甲店)这个地方，替我弄个行车路线并发到车机吧", "session", query="星巴克(甲店)", mode="navigate")
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once()

    async def test_ai_search_never_sends_even_with_one_exact_match(self):
        self.mock_branches("星巴克(甲店)")
        result = await navigation.route_ai_navigation("附近有星巴克(甲店)吗？", "session", query="星巴克(甲店)", mode="search")
        self.assertFalse(result["requires_selection"])
        self.assertFalse(result["navigation_sent"])
        self.send.assert_not_awaited()

    async def test_ai_real_original_request_uses_current_device_and_returns_branches(self):
        self.location.return_value = {"data_source": "cached", "lat": None, "lon": None}
        self.client_location.get.return_value = AsyncMock(return_value={"lat": 30.3, "lon": 120.4})
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        result = await navigation.route_ai_navigation("呃,星巴克,你帮我规划一条线路,然后发到车机吧", "session", query="星巴克", mode="navigate")
        self.assertFalse(result["requires_selection"])
        self.assertFalse(result["navigation_sent"])
        self.search.assert_awaited_once_with("星巴克", 30.3, 120.4, coord_type=1, discover=True)
        self.send.assert_not_awaited()

    async def test_ai_city_and_shop_can_be_separated_in_original_speech_without_invention(self):
        self.branch_choice.return_value = (0, True, "用户要求前往第一项")
        self.mock_branches("星巴克(甲店)")
        result = await navigation.route_ai_navigation("在南京帮我导航去星巴克(甲店)，发到车机", "session", query="南京市星巴克(甲店)", mode="navigate")
        self.assertTrue(result["navigation_sent"])
        self.search.assert_awaited_once_with("南京市星巴克(甲店)", 0.0, 0.0, discover=True)
        self.location.assert_not_awaited()

    async def test_ai_invented_place_or_city_is_rejected_by_model_before_submission(self):
        self.branch_choice.side_effect = ServiceError("原话与拟议的导航不符")
        for query in ("瑞幸", "上海市星巴克", "星巴克(模型编造店)"):
            with self.subTest(query=query):
                result = await navigation.route_ai_navigation("帮我规划南京市星巴克的线路发到车机", "session", query=query, mode="navigate")
                self.assertFalse(result["ok"])
        self.branch_choice.assert_awaited()
        self.send.assert_not_awaited()

    async def test_ai_select_uses_only_frozen_index_and_requires_actual_user_selection(self):
        self.branch_choice.side_effect = [(0, True, "选择第一家"), ServiceError("原话没有选择"), (1, True, "选择第二家")]
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        await navigation.route_ai_navigation("找南京市星巴克", "session", query="南京市星巴克", mode="search")
        wrong = await navigation.route_ai_navigation("导航到第一家", "session", mode="select", index=2)
        self.assertFalse(wrong["ok"])
        invented = await navigation.route_ai_navigation("把星巴克发到车机", "session", mode="select", index=2)
        self.assertFalse(invented["ok"])
        valid = await navigation.route_ai_navigation("就第二家吧", "session", mode="select", index=2)
        self.assertTrue(valid["navigation_sent"])
        self.send.assert_awaited_once_with([{"name": "星巴克(乙店)", "lat": 30.12, "lon": 120.22}])

    async def test_ai_nearest_requires_explicit_user_preference_and_distance_evidence(self):
        self.branch_choice.side_effect = [ServiceError("没有要求最近"), (1, True, "选择最近")]
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)", distances=[500, 100])
        denied = await navigation.route_ai_navigation("把星巴克发到车机", "session", query="星巴克", mode="nearest")
        self.assertFalse(denied["ok"])
        self.send.assert_not_awaited()
        self.search.reset_mock()
        result = await navigation.route_ai_navigation("帮我去最近的星巴克，发到车机", "session", query="星巴克", mode="nearest")
        self.assertTrue(result["navigation_sent"])
        self.search.assert_awaited_once_with("星巴克", 30.0, 120.0, nearest=True, discover=True)
        self.send.assert_awaited_once_with([{"name": "星巴克(乙店)", "lat": 30.12, "lon": 120.22}])

    async def test_ai_model_cannot_pick_one_of_multiple_frozen_places_by_putting_it_in_query(self):
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        await navigation.route_ai_navigation("找南京市星巴克", "session", query="南京市星巴克", mode="search")
        result = await navigation.route_ai_navigation("把刚才那个发到车机", "session", query="星巴克(甲店)", mode="navigate")
        self.assertFalse(result["requires_selection"])
        self.assertFalse(result["navigation_sent"])
        self.send.assert_not_awaited()

    async def test_ai_exact_named_frozen_branch_does_not_requery_or_accept_edited_returned_coordinates(self):
        self.branch_choice.return_value = (1, True, "用户指定乙店")
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)")
        result = await navigation.route_ai_navigation("找南京市星巴克", "session", query="南京市星巴克", mode="search")
        result["executed"][0]["result"]["pois"][1].update(lat=1,lon=2,name="changed")
        self.search.reset_mock(); self.location.reset_mock()
        selected = await navigation.route_ai_navigation("帮我把星巴克(乙店)发到车机", "session", query="星巴克(乙店)", mode="navigate")
        self.assertTrue(selected["navigation_sent"])
        self.send.assert_awaited_once_with([{"name": "星巴克(乙店)", "lat": 30.12, "lon": 120.22}])
        self.search.assert_not_awaited(); self.location.assert_not_awaited()

    async def test_ai_selection_is_session_bound_and_expires(self):
        self.mock_branches("星巴克(甲店)")
        await navigation.route_ai_navigation("找南京市星巴克", "session", query="南京市星巴克", mode="search")
        other = await navigation.route_ai_navigation("导航到第一家", "other", mode="select", index=1)
        self.assertFalse(other["ok"])
        created = navigation._sessions["session"]["created"]
        with patch.object(navigation.time, "monotonic", return_value=created + navigation.CANDIDATE_TTL + 1):
            expired = await navigation.route_ai_navigation("导航到第一家", "session", mode="select", index=1)
        self.assertFalse(expired["ok"])
        self.send.assert_not_awaited()

    async def test_ai_read_question_negation_and_conditional_cannot_be_submitted(self):
        self.branch_choice.side_effect = ServiceError("原话与拟议的导航不符")
        for intent in ("查询星巴克", "不要把星巴克发到车机", "如果有空再去星巴克", "星巴克路线能发到车机吗？"):
            with self.subTest(intent=intent):
                result = await navigation.route_ai_navigation(intent, "session", query="星巴克", mode="navigate")
                self.assertFalse(result["ok"])
        self.branch_choice.assert_awaited()
        self.send.assert_not_awaited()

    async def test_ai_timeout_consumes_frozen_selection_without_replay(self):
        self.branch_choice.return_value = (0, True, "用户要求前往第一项")
        self.mock_branches("星巴克(甲店)")
        self.send.side_effect = ServiceError("timeout unknown")
        first = await navigation.route_ai_navigation("把星巴克(甲店)发到车机", "session", query="星巴克(甲店)", mode="navigate")
        self.assertFalse(first["ok"])
        self.assertTrue(first["navigation_submitted"])
        again = await navigation.route_ai_navigation("把星巴克(甲店)发到车机", "session", query="星巴克(甲店)", mode="navigate")
        self.assertFalse(again["ok"])
        self.send.assert_awaited_once()


    async def test_ai_cannot_infer_city_from_a_dish_name(self):
        self.branch_choice.side_effect = ServiceError("原话与拟议的导航不符")
        result = await navigation.route_ai_navigation("帮我导航到北京烤鸭店并发到车机", "session", query="北京市北京烤鸭店", mode="navigate")
        self.assertFalse(result["ok"])
        self.branch_choice.assert_awaited()
        self.send.assert_not_awaited()

    async def test_ai_nearest_information_question_is_not_navigation_authorization(self):
        self.branch_choice.side_effect = ServiceError("原话与拟议的导航不符")
        self.mock_branches("星巴克(甲店)", "星巴克(乙店)", distances=[500, 100])
        await navigation.route_ai_navigation("找南京市星巴克", "session", query="南京市星巴克", mode="search")
        self.search.reset_mock(); self.location.reset_mock()
        result = await navigation.route_ai_navigation("最近的星巴克在哪里", "session", query="星巴克", mode="nearest")
        self.assertFalse(result["ok"])
        self.branch_choice.assert_awaited()
        self.send.assert_not_awaited()


    async def test_structured_nearest_radius_is_forwarded_without_expansion(self):
        self.branch_choice.return_value = (0, True, "用户要求前往第一项")
        self.mock_branches("星巴克(甲店)", distances=[3172])
        result = await navigation.route_ai_navigation("帮我导航到五公里内最近的星巴克", "session", query="星巴克", mode="nearest", radius_m=5000)
        self.assertTrue(result["navigation_sent"])
        self.search.assert_awaited_once_with("星巴克", 30.0, 120.0, nearest=True, radius=5000, discover=True)

    async def test_structured_upper_bound_cannot_submit_outside_or_unmeasured_candidate(self):
        self.branch_choice.return_value = (0, True, "用户要求前往第一项")
        for distance in (3172, None):
            with self.subTest(distance=distance):
                navigation._attempts.clear()
                navigation._sessions.clear(); self.search.reset_mock(); self.send.reset_mock()
                self.mock_branches("星巴克(甲店)", distances=[distance])
                result = await navigation.route_ai_navigation("帮我导航到三公里内最近的星巴克", "session", query="星巴克", mode="nearest", radius_m=3000)
                self.assertFalse(result["navigation_sent"])
                self.search.assert_awaited_once_with("星巴克", 30.0, 120.0, nearest=True, radius=3000, discover=True)
                self.send.assert_not_awaited()

    async def test_nearest_never_auto_selects_fuzzy_unrelated_brand_even_if_it_is_closer(self):
        self.branch_choice.return_value = (1, True, "第二项是最近的匹配品牌")
        self.mock_branches("瑞幸咖啡", "商场 Starbucks 咖啡", distances=[100, 3172])
        result = await navigation.route_ai_navigation("导航到最近的星巴克", "session", query="星巴克", mode="nearest")
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once_with([{"name": "商场 Starbucks 咖啡", "lat": 30.12, "lon": 120.22}])

    async def test_only_fuzzy_unrelated_nearest_results_do_not_send_navigation(self):
        self.mock_branches("瑞幸咖啡", distances=[100])
        result = await navigation.route_ai_navigation("导航到最近的星巴克", "session", query="星巴克", mode="nearest")
        self.assertFalse(result["navigation_sent"])
        self.assertFalse(result["requires_selection"])
        self.branch_choice.assert_awaited_once()
        self.send.assert_not_awaited()

    async def test_new_upper_bound_is_also_enforced_on_frozen_candidate_selection(self):
        self.branch_choice.return_value = (0, True, "用户要求前往第一项")
        self.mock_branches("星巴克(甲店)", distances=[3172])
        await navigation.route_ai_navigation("查询星巴克", "session", query="星巴克", mode="search")
        result = await navigation.route_ai_navigation("导航到第一家，范围限定三公里", "session", mode="select", index=1, radius_m=3000)
        self.assertFalse(result["navigation_sent"])
        self.assertIn("范围", result["error"])
        self.send.assert_not_awaited()

    async def test_invalid_ai_radius_is_rejected_before_location_or_search(self):
        for radius in (0, -1, 50001, True, 1.5):
            with self.subTest(radius=radius):
                result = await navigation.route_ai_navigation("导航到星巴克", "session", query="星巴克", mode="navigate", radius_m=radius)
                self.assertFalse(result["ok"])
        self.search.assert_not_awaited(); self.location.assert_not_awaited(); self.send.assert_not_awaited()


    async def test_ai_navigate_planning_request_can_delegate_branch_choice_and_send(self):
        self.mock_branches("咖啡甲店", "咖啡乙店", distances=[800, 500])
        self.branch_choice.return_value = (1, True, "符合地点要求")
        raw = "帮我规划一条去咖啡店的路线"
        result = await navigation.route_ai_navigation(raw, "session", query="咖啡", mode="navigate")
        self.assertTrue(result["navigation_sent"])
        self.send.assert_awaited_once_with([{"name": "咖啡乙店", "lat": 30.12, "lon": 120.22}])
        task, evidence = self.branch_choice.await_args.args
        self.assertIn("单点导航", task)
        self.assertEqual(evidence["speech"], raw)
        self.assertEqual(evidence["mode"], "navigate")
        self.assertEqual(evidence["destination"], "咖啡")
        self.assertEqual(evidence["options"], [
            {"name": "咖啡甲店", "address": "南京市示例地址", "distance_m": 800},
            {"name": "咖啡乙店", "address": "南京市示例地址", "distance_m": 500}])
        payload = json.dumps(evidence, ensure_ascii=False)
        self.assertNotIn('"lat"', payload)
        self.assertNotIn('"lon"', payload)
        self.assertNotIn("candidate_id", payload)

    async def test_ai_unique_complete_match_uses_model_intent_before_send(self):
        self.branch_choice.return_value = (0, True, "用户要求前往第一项")
        self.mock_branches("咖啡甲店", "咖啡乙店")
        result = await navigation.route_ai_navigation("导航到咖啡甲店", "session", query="咖啡甲店", mode="navigate")
        self.assertTrue(result["navigation_sent"])
        self.branch_choice.assert_awaited_once()
        self.send.assert_awaited_once_with([{"name": "咖啡甲店", "lat": 30.11, "lon": 120.21}])

    async def test_ai_one_inexact_branch_is_semantically_verified_before_send(self):
        self.mock_branches("咖啡甲店")
        self.branch_choice.return_value = (0, True, "地点吻合")
        result = await navigation.route_ai_navigation("帮我导航去咖啡", "session", query="咖啡", mode="navigate")
        self.assertTrue(result["navigation_sent"])
        self.branch_choice.assert_awaited_once()
        self.send.assert_awaited_once()

    async def test_ai_generic_planning_can_choose_from_same_session_without_requery(self):
        self.mock_branches("咖啡甲店", "咖啡乙店")
        await navigation.route_ai_navigation("搜索咖啡", "session", query="咖啡", mode="search")
        self.search.reset_mock()
        self.branch_choice.return_value = (1, True, "符合地点要求")
        result = await navigation.route_ai_navigation("帮我规划一下路线", "session", mode="navigate")
        self.assertTrue(result["navigation_sent"])
        self.search.assert_not_awaited()
        self.send.assert_awaited_once_with([{"name": "咖啡乙店", "lat": 30.12, "lon": 120.22}])

    async def test_ai_branch_model_refusal_or_failure_never_sends(self):
        self.mock_branches("咖啡甲店", "咖啡乙店")
        self.branch_choice.return_value = (0, False, "没有可靠候选")
        result = await navigation.route_ai_navigation("帮我规划去咖啡的路线", "session", query="咖啡", mode="navigate")
        self.assertFalse(result["requires_selection"])
        self.assertFalse(result["navigation_sent"])
        self.branch_choice.side_effect = ServiceError("没有找到可靠候选")
        failed = await navigation.route_ai_navigation("导航去咖啡", "session", query="咖啡", mode="navigate")
        self.assertFalse(failed["ok"])
        self.send.assert_not_awaited()

    async def test_ai_branch_model_indices_and_send_flag_are_strictly_validated(self):
        self.mock_branches("咖啡甲店", "咖啡乙店")
        for choice in ((-1, True, ""), (2, True, ""), (True, True, ""), ("1", True, ""), (0, 1, "")):
            with self.subTest(choice=choice):
                navigation._attempts.clear()
                navigation._sessions.clear()
                self.branch_choice.return_value = choice
                result = await navigation.route_ai_navigation("导航去咖啡", "session", query="咖啡", mode="navigate")
                self.assertFalse(result["ok"])
        self.send.assert_not_awaited()

    async def test_ai_preview_search_only_and_negation_cannot_be_overruled_by_ranker(self):
        self.mock_branches("咖啡甲店", "咖啡乙店")
        self.branch_choice.return_value = (0, True, "符合地点要求")
        for raw in ("先看看去咖啡的路线", "只看咖啡导航", "只搜索咖啡不要导航", "预览去咖啡的路线", "先不导航去咖啡", "咖啡的路线暂不发", "只规划咖啡路线", "不要去咖啡"):
            with self.subTest(raw=raw):
                result = await navigation.route_ai_navigation(raw, "session", query="咖啡", mode="search")
                self.assertFalse(result["navigation_sent"])
                self.assertFalse(result["requires_selection"])
        self.assertTrue(self.search.await_count)
        self.branch_choice.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_ai_search_select_nearest_rank_real_candidates_only_for_writes(self):
        self.branch_choice.return_value = (1, True, "用户选第二家")
        self.mock_branches("咖啡甲店", "咖啡乙店", distances=[500, 100])
        searched = await navigation.route_ai_navigation("先看看咖啡", "session", query="咖啡", mode="search")
        self.assertFalse(searched["requires_selection"])
        self.send.assert_not_awaited()
        selected = await navigation.route_ai_navigation("导航到第二家", "session", mode="select", index=2)
        self.assertTrue(selected["navigation_sent"])
        navigation._attempts.clear()
        navigation._sessions.clear()
        closest = await navigation.route_ai_navigation("导航到最近的咖啡", "session", query="咖啡", mode="nearest")
        self.assertTrue(closest["navigation_sent"])
        self.assertEqual(self.send.await_count, 2)
        self.assertEqual(self.branch_choice.await_count, 2)

    async def test_ai_interrupted_before_work_does_not_search_choose_or_send(self):
        result = await navigation.route_ai_navigation("导航去咖啡", "session", query="咖啡", mode="navigate", still_current=lambda: False)
        self.assertFalse(result["navigation_sent"])
        self.assertIn("打断", result["error"])
        self.location.assert_not_awaited()
        self.search.assert_not_awaited()
        self.branch_choice.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_ai_interrupted_during_map_lookup_cannot_send_even_exact_branch(self):
        self.mock_branches("咖啡甲店")
        response = self.search.return_value
        active = True
        async def interrupted_map(*args, **kwargs):
            nonlocal active
            active = False
            return response
        self.search.side_effect = interrupted_map
        result = await navigation.route_ai_navigation("导航去咖啡甲店", "session", query="咖啡甲店", mode="navigate", still_current=lambda: active)
        self.assertFalse(result["navigation_sent"])
        self.branch_choice.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_ai_interrupted_during_branch_selection_never_sends(self):
        self.mock_branches("咖啡甲店", "咖啡乙店")
        active = True
        async def interrupted_choice(*args):
            nonlocal active
            active = False
            return 1, True, "符合地点要求"
        self.branch_choice.side_effect = interrupted_choice
        result = await navigation.route_ai_navigation("帮我规划去咖啡的路线", "session", query="咖啡", mode="navigate", still_current=lambda: active)
        self.assertFalse(result["navigation_sent"])
        self.assertIn("打断", result["error"])
        self.send.assert_not_awaited()

    async def test_ai_replaced_or_expired_candidates_during_ranker_cannot_send(self):
        self.mock_branches("咖啡甲店", "咖啡乙店")
        for change in ("replace", "expire"):
            with self.subTest(change=change):
                navigation._attempts.clear()
                navigation._sessions.clear()
                async def invalidated_choice(*args):
                    if change == "replace":
                        navigation._sessions["session"] = {"created": navigation.time.monotonic()}
                    else:
                        navigation._sessions["session"]["created"] -= navigation.CANDIDATE_TTL + 1
                    return 0, True, "符合地点要求"
                self.branch_choice.side_effect = invalidated_choice
                result = await navigation.route_ai_navigation("导航去咖啡", "session", query="咖啡", mode="navigate")
                self.assertFalse(result["navigation_sent"])
                self.assertIn("替换或过期", result["error"])
        self.send.assert_not_awaited()

    async def test_ai_branch_timeout_allows_reconsideration_without_implicit_replay(self):
        self.mock_branches("咖啡甲店", "咖啡乙店")
        self.branch_choice.return_value = (0, True, "符合地点要求")
        self.send.side_effect = ServiceError("timeout unknown")
        first = await navigation.route_ai_navigation("导航去咖啡", "session", query="咖啡", mode="navigate")
        again = await navigation.route_ai_navigation("导航去咖啡", "session", query="咖啡", mode="navigate")
        self.assertTrue(first["navigation_submitted"])
        self.assertFalse(again["navigation_sent"])
        self.assertEqual(self.branch_choice.await_count, 2)
        self.assertEqual(self.branch_choice.await_args.args[1]["last_navigation"]["receipt_status"], "unknown")
        self.send.assert_awaited_once()

    async def test_ai_branch_choice_still_enforces_explicit_radius_before_submission(self):
        self.mock_branches("咖啡甲店", "咖啡乙店", distances=[3500, 1000])
        self.branch_choice.return_value = (0, True, "模型判断")
        result = await navigation.route_ai_navigation("导航去三公里内的咖啡", "session", query="咖啡", mode="navigate", radius_m=3000)
        self.assertFalse(result["navigation_sent"])
        self.assertIn("范围", result["error"])
        self.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
