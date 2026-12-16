"""Deterministic voice shortcuts: mock every integration, never contact a car."""
import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.core import config
from app.services import voice_actions as actions
from app.services.errors import ServiceError


class VoiceActionsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.climate = {
            "inside_temp": 21.5, "outside_temp": 11, "driver_temp_setting": 23,
            "passenger_temp_setting": 24, "is_climate_on": True,
        }
        self.emit = self.start_patch(actions.log_bus, "emit", AsyncMock())
        self.execute = self.start_patch(actions.tesla_fleet, "execute", AsyncMock(return_value={"ok": True}))
        self.read_climate = self.start_patch(actions.tesla, "get_climate_state", AsyncMock(side_effect=lambda: {"climate_state": dict(self.climate)}))
        self.read_position = self.start_patch(actions.tesla, "get_location_and_battery", AsyncMock(return_value={
            "data_source": "live", "battery_level": 53, "battery_range_km": 240, "lat": 30.2, "lon": 120.3,
        }))
        self.read_data = self.start_patch(actions.tesla, "get_data", AsyncMock())
        self.update_env = self.start_patch(config, "update_env", Mock(side_effect=AssertionError("voice action wrote configuration")))
        self.network = patch("httpx.AsyncClient", side_effect=AssertionError("unexpected model/network request"))
        self.network.start(); self.addCleanup(self.network.stop)
        token = actions.location_provider.set(None)
        self.addCleanup(actions.location_provider.reset, token)

    def start_patch(self, target, name, replacement):
        item = patch.object(target, name, replacement)
        item.start(); self.addCleanup(item.stop)
        return replacement

    def tearDown(self):
        self.update_env.assert_not_called()

    async def test_user_temperature_query_reads_directly_without_vehicle_mutation(self):
        result = await actions.route_direct("queries", "帮我查一下当前车辆温度")
        self.assertTrue(result["ok"])
        data = result["executed"][0]["result"]
        self.assertEqual(data["data_source"], "live")
        self.assertEqual(data["climate_state"]["inside_temp"], 21.5)
        self.execute.assert_not_awaited()
        self.read_climate.assert_awaited_once_with()

    async def test_temperature_control_reads_back_but_really_sends_the_set_command(self):
        result = await actions.route_direct("climate", "把车内温度从20.5度调到23度", context_id="conversation_1")
        self.assertTrue(result["ok"])
        self.execute.assert_awaited_once_with("vehicle_set_temps", {"driver_temp": 23., "passenger_temp": 23.},
            context_id="conversation_1", request_intent="把车内温度从20.5度调到23度")
        self.assertFalse(result["state_verified"], "passenger readback remains 24, so this must not claim completion")

    async def test_actual_failed_temperature_wording_and_polite_variants_send_the_target_once(self):
        phrases = [
            ("把车内空调给我设置成二十三度", 23),
            ("把车内空调设置成二十三度", 23),
            ("把车内空调给我设置到二十三度", 23),
            ("请把车内空调帮我调整到二十三度吧", 23),
            ("空调帮我调到二十三点五度", 23.5),
            ("帮我把车内的空调的温度设定为二十二度半", 22.5),
            ("空调给我设到２３．５℃", 23.5),
            ("把温度调一下到二十三度，谢谢", 23),
        ]
        for phrase, target in phrases:
            with self.subTest(phrase=phrase):
                self.execute.reset_mock()
                self.read_climate.reset_mock()
                result = await actions.route_direct("climate", phrase, context_id="actual-reproduction")
                self.assertIsNotNone(result)
                self.assertTrue(result["ok"])
                self.execute.assert_awaited_once_with("vehicle_set_temps", {
                    "driver_temp": target, "passenger_temp": target,
                }, context_id="actual-reproduction", request_intent=phrase)
                self.read_climate.assert_awaited_once_with()

    async def test_model_selected_temperature_does_not_need_a_shortcut_template(self):
        phrase = "车里有些冷，麻烦把空调帮我暖到二十三度，就这样"
        self.assertIsNone(actions.parse_control(phrase))
        with patch.object(actions, "parse_control", side_effect=AssertionError("model plan must not depend on shortcut matching")):
            plan = actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23)
            result = await actions.execute_plan("climate", phrase, plan, context_id="model-session")
        self.assertTrue(result["ok"])
        self.execute.assert_awaited_once_with("vehicle_set_temps", {"driver_temp": 23, "passenger_temp": 23},
            context_id="model-session", request_intent=phrase)

    async def test_model_polite_request_is_allowed_but_capability_question_is_not(self):
        for phrase in ("能不能帮我把空调升到二十三度", "你能帮我把空调调到二十三度吗？",
                       "请问能不能，帮我把空调调整到二十三度？", "帮我把空调升到23度，好吗？"):
            with self.subTest(phrase=phrase):
                self.execute.reset_mock()
                plan = actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23)
                result = await actions.execute_plan("climate", phrase, plan)
                self.assertTrue(result["ok"])
                self.execute.assert_awaited_once()
        for phrase in ("空调能不能设置成23度", "怎么把空调设置成23度", "能不能帮我解释一下怎么设置空调23度",
                       "帮我解释空调设置成23度可以吗", "帮我把空调设置成23度了吗"):
            with self.subTest(phrase=phrase), self.assertRaises(ServiceError):
                actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23)

    def test_model_temperature_parameters_are_validated_without_substituting_the_old_reading(self):
        phrase = "车内空调21.5度，设置成23度"
        self.assertEqual(actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23),
                         [("set_temps", {"driver_temp": 23, "passenger_temp": 23})])
        for args in ({"driver_temp": 21.5, "passenger_temp": 21.5}, {"driver_temp": 23, "passenger_temp": 24},
                     {"driver_temp": 23}, {"driver_temp": float("nan"), "passenger_temp": 23},
                     {"driver_temp": "23", "passenger_temp": 23}, {"driver_temp": True, "passenger_temp": 23}):
            with self.subTest(args=args), self.assertRaises(ServiceError):
                actions.model_temperature_plan(phrase, **args)
        for target in (14, 29, 23.1):
            with self.subTest(target=target), self.assertRaises(ServiceError):
                actions.model_temperature_plan(f"把空调调到{target}度", driver_temp=target, passenger_temp=target)

    def test_model_query_negation_condition_and_history_are_never_promoted_to_control(self):
        phrases = ("不要把空调升到23度", "如果我上车就把空调调到23度", "刚才把空调调到23度",
                   "昨天空调设成23度", "已经把空调调到23度", "空调设置成23度了吗", "查询空调温度",
                   "上次把空调调到23度", "原来空调设置为23度", "当时把空调调到23度",
                   "现在主驾23度副驾25度", "车内空调21.5度", "把烤箱温度调到23度")
        for phrase in phrases:
            with self.subTest(phrase=phrase), self.assertRaises(ServiceError):
                actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23)
        self.execute.assert_not_awaited()

    async def test_model_single_zone_preserves_other_actual_setting_without_mutating_the_input_plan(self):
        phrase = "主驾有点冷，帮我升到二十二度半，其他不变"
        plan = actions.model_temperature_plan(phrase, driver_temp=22.5)
        self.assertEqual(plan, [("set_temps", {"driver_temp": 22.5})])
        result = await actions.execute_plan("climate", phrase, plan)
        self.assertTrue(result["ok"])
        self.execute.assert_awaited_once_with("vehicle_set_temps", {"driver_temp": 22.5, "passenger_temp": 24},
                                            context_id=None, request_intent=phrase)
        self.assertEqual(plan, [("set_temps", {"driver_temp": 22.5})])
        self.assertEqual(self.read_climate.await_count, 2)

    def test_model_cannot_expand_one_zone_or_swap_two_distinct_targets(self):
        with self.assertRaises(ServiceError):
            actions.model_temperature_plan("主驾帮我调到23度", driver_temp=23, passenger_temp=23)
        with self.assertRaises(ServiceError):
            actions.model_temperature_plan("副驾帮我调到23度", driver_temp=23)
        phrase = "我希望主驾调到22度，副驾设置成25度"
        self.assertEqual(actions.model_temperature_plan(phrase, driver_temp=22, passenger_temp=25),
                         [("set_temps", {"driver_temp": 22, "passenger_temp": 25})])
        for args in ({"driver_temp": 25, "passenger_temp": 22}, {"driver_temp": 25, "passenger_temp": 25},
                     {"driver_temp": 22}):
            with self.subTest(args=args), self.assertRaises(ServiceError):
                actions.model_temperature_plan(phrase, **args)

    def test_model_shared_and_ordered_separate_zone_targets_remain_explicit(self):
        self.assertEqual(actions.model_temperature_plan("主驾和副驾都调到23度", driver_temp=23, passenger_temp=23),
                         [("set_temps", {"driver_temp": 23, "passenger_temp": 23})])
        self.assertEqual(actions.model_temperature_plan("副驾和主驾分别设置成25度和22度", driver_temp=22, passenger_temp=25),
                         [("set_temps", {"driver_temp": 22, "passenger_temp": 25})])
        self.assertEqual(actions.model_temperature_plan("主副驾分别调到22度和25度", driver_temp=22, passenger_temp=25),
                         [("set_temps", {"driver_temp": 22, "passenger_temp": 25})])
        with self.assertRaises(ServiceError):
            actions.model_temperature_plan("两侧分别调到22度和25度", driver_temp=22, passenger_temp=25)

    def test_model_preserve_zone_clause_does_not_allow_that_zone_to_be_changed(self):
        phrase = "主驾调到23度，副驾保持不变"
        self.assertEqual(actions.model_temperature_plan(phrase, driver_temp=23), [("set_temps", {"driver_temp": 23})])
        with self.assertRaises(ServiceError):
            actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23)

    def test_model_short_follow_up_requires_trusted_climate_context(self):
        for phrase in ("那设置成23度", "那么帮我调到二十三度", "调到二十三度"):
            with self.subTest(phrase=phrase):
                with self.assertRaises(ServiceError):
                    actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23)
                self.assertEqual(actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23, contextual=True),
                                 [("set_temps", {"driver_temp": 23, "passenger_temp": 23})])
        with self.assertRaises(ServiceError):
            actions.model_temperature_plan("二三四零一六", driver_temp=23, passenger_temp=23, contextual=True)
        with self.assertRaises(ServiceError):
            actions.model_temperature_plan("那不要设置成23度", driver_temp=23, passenger_temp=23, contextual=True)

    async def test_model_may_only_start_ac_when_that_action_was_explicitly_requested(self):
        with self.assertRaises(ServiceError):
            actions.model_temperature_plan("把空调温度设成23度", driver_temp=23, passenger_temp=23, start_ac=True)
        with self.assertRaises(ServiceError):
            actions.model_temperature_plan("打开空调并调到23度", driver_temp=23, passenger_temp=23)
        phrase = "麻烦开空调，再把温度弄到23度"
        plan = actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23, start_ac=True)
        self.assertEqual(plan, [("auto_conditioning_start", {}), ("set_temps", {"driver_temp": 23, "passenger_temp": 23})])
        result = await actions.execute_plan("climate", phrase, plan)
        self.assertTrue(result["ok"])
        self.assertEqual([call.args[0] for call in self.execute.await_args_list],
                         ["vehicle_auto_conditioning_start", "vehicle_set_temps"])
        self.assertEqual(actions.model_temperature_plan("能不能帮我打开空调", start_ac=True), [("auto_conditioning_start", {})])

    async def test_execute_plan_preserves_failure_stop_no_replay_and_read_only_boundary(self):
        phrase = "打开空调并设置到23度"
        plan = actions.model_temperature_plan(phrase, driver_temp=23, passenger_temp=23, start_ac=True)
        self.execute.side_effect = ServiceError("请求超时，执行结果未知")
        result = await actions.execute_plan("climate", phrase, plan)
        self.assertFalse(result["ok"])
        self.execute.assert_awaited_once()
        self.read_climate.assert_not_awaited()
        self.execute.reset_mock()
        self.assertFalse((await actions.execute_plan("queries", phrase, plan))["ok"])
        self.assertFalse((await actions.execute_plan("climate", phrase, [plan[-1], plan[-1]]))["ok"])
        self.execute.assert_not_awaited()

    async def test_execute_model_single_zone_does_not_start_ac_when_readback_is_off(self):
        self.climate.update(is_climate_on=False)
        phrase = "副驾有点冷，帮我设置成二十五度"
        plan = actions.model_temperature_plan(phrase, passenger_temp=25)
        result = await actions.execute_plan("climate", phrase, plan)
        self.assertIs(result["is_climate_on"], False)
        self.assertIn("没有主动开机", result["message"])
        self.execute.assert_awaited_once()
        self.assertEqual(self.execute.await_args.args[0], "vehicle_set_temps")

    async def test_current_temperature_and_requested_temperature_in_same_utterance_are_distinct(self):
        for phrase in ("车内空调21.5度，设置成23度", "车内空调现在是二十一点五度，给我设置成二十三度",
                       "把车内空调从21.5度帮我调整到23度", "车内空调21.5，设置成23度"):
            with self.subTest(phrase=phrase):
                self.execute.reset_mock()
                result = await actions.route_direct("climate", phrase)
                self.assertTrue(result["ok"])
                self.execute.assert_awaited_once()
                self.assertEqual(self.execute.await_args.args[:2], ("vehicle_set_temps", {
                    "driver_temp": 23, "passenger_temp": 23,
                }))

    async def test_actual_filler_question_reads_setting_state_without_control(self):
        for phrase in ("现在车内空调呃,设定的是多少度", "现在车内空调设定的是多少度",
                       "帮我看看现在车内空调设定多少度", "现在车内空调温度是多少度"):
            with self.subTest(phrase=phrase):
                self.read_climate.reset_mock()
                self.assertEqual(actions.read_kind(phrase), "climate")
                result = await actions.route_direct("queries", phrase)
                self.assertTrue(result["ok"])
                self.assertEqual(result["executed"][0]["result"]["climate_state"]["driver_temp_setting"], 23)
                self.read_climate.assert_awaited_once()
                self.execute.assert_not_awaited()

    async def test_negated_conditional_historical_and_question_phrases_do_not_control_temperature(self):
        phrases = ("不要把车内空调给我设置成二十三度", "别把空调调成23度", "不需要把温度设成23度",
                   "如果我上车，把温度设置成23度", "能不能把车内空调设置成23度", "怎么把空调设置成23度",
                   "把空调设置成23度了吗", "把空调设置成23度？", "我刚才把空调设置成23度",
                   "已经把空调设置成23度", "现在空调21.5度，可以设置成23度吗")
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIsNone(actions.parse_control(phrase))
                await actions.route_direct("climate", phrase)
                self.execute.assert_not_awaited()

    async def test_short_follow_up_or_bare_temperature_does_not_invent_a_domain(self):
        for phrase in ("调到二十三度", "设置成二十三度", "二十三度", "二三四零一六", "空调23度"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(actions.parse_control(phrase))
                self.assertIsNone(await actions.route_direct("climate", phrase))
        self.execute.assert_not_awaited()

    def test_number_normalizer_remains_shared_and_preserves_percentage_words(self):
        for phrase, expected in (("二十三点五", "23.5"), ("二十二度半", "22.5度"),
                                 ("百分之一百", "百分之100"), ("百分之九十九", "百分之99"),
                                 ("一百零五", "105"), ("二三四零一六", "234016")):
            with self.subTest(phrase=phrase):
                self.assertEqual(actions._numbers(phrase), expected)

    async def test_chinese_numbers_half_degrees_and_repeated_actual_requests(self):
        for phrase, value in [("把车内温度调到二十三度", 23), ("把车内温度设为二十三点五度", 23.5),
                              ("把车内温度调到二十五度半", 25.5), ("把车内温度调到二十二度", 22)]:
            with self.subTest(phrase=phrase):
                self.execute.reset_mock()
                result = await actions.route_direct("climate", phrase)
                self.assertTrue(result["ok"])
                self.assertEqual(self.execute.await_args.args[1], {"driver_temp": value, "passenger_temp": value})

    async def test_chinese_hundred_percent_charge_limit(self):
        result = await actions.route_direct("charging", "把充电上限设为百分之一百")
        self.assertIsNotNone(result)
        self.assertTrue(result["ok"])
        self.assertEqual(self.execute.await_args.args[:2], ("vehicle_set_charge_limit", {"percent": 100}))

    async def test_combined_air_conditioning_and_temperature_execute_in_order(self):
        result = await actions.route_direct("climate", "打开空调并调到23度")
        self.assertTrue(result["ok"])
        self.assertEqual([call.args[0] for call in self.execute.await_args_list],
                         ["vehicle_auto_conditioning_start", "vehicle_set_temps"])
        self.assertEqual(len(result["executed"]), 2)

    async def test_combined_plan_stops_at_first_rejection_without_replay(self):
        self.execute.side_effect = [{"ok": False, "error": "vehicle unavailable"}, {"ok": True}]
        result = await actions.route_direct("climate", "打开空调并调到23度")
        self.assertFalse(result["ok"])
        self.assertIn("vehicle unavailable", result["error"])
        self.execute.assert_awaited_once()
        self.assertEqual(len(result["executed"]), 1)
        self.read_climate.assert_not_awaited()

    async def test_second_command_failure_is_explicit_after_first_succeeds(self):
        self.execute.side_effect = [{"ok": True}, {"ok": False, "error": "temperature rejected"}]
        result = await actions.route_direct("climate", "打开空调并调到23度")
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["executed"]), 2)
        self.assertIn("temperature rejected", result["error"])
        self.assertEqual(self.execute.await_count, 2)
        self.read_climate.assert_not_awaited()

    async def test_vehicle_exception_does_not_repeat_a_write(self):
        self.execute.side_effect = ServiceError("timeout; outcome unknown")
        result = await actions.route_direct("body", "锁车")
        self.assertFalse(result["ok"])
        self.assertIn("outcome unknown", result["error"])
        self.execute.assert_awaited_once()

    async def test_temperature_readback_match_and_mismatch_are_distinct(self):
        self.climate.update(driver_temp_setting=23, passenger_temp_setting=23)
        result = await actions.route_direct("climate", "把温度调到23度")
        self.assertTrue(result["state_verified"])
        self.assertEqual(result["settings_readback"], {"driver_temp": 23, "passenger_temp": 23})
        self.climate["passenger_temp_setting"] = 20.5
        result = await actions.route_direct("climate", "把温度调到23度")
        self.assertFalse(result["state_verified"])
        self.assertIn("尚未读到一致", result["message"])

    async def test_matching_setpoint_with_ac_off_is_not_claimed_as_heating_or_started(self):
        self.climate.update(driver_temp_setting=23, passenger_temp_setting=23, is_climate_on=False)
        result = await actions.route_direct("climate", "把车内空调给我设置成二十三度")
        self.assertTrue(result["ok"])
        self.assertTrue(result["state_verified"], "temperature-setting verification remains distinct from the A/C switch")
        self.assertIs(result["is_climate_on"], False)
        self.assertIn("空调当前未启动", result["message"])
        self.assertIn("没有主动开机", result["message"])
        self.assertNotIn("实际气温会逐渐变化", result["message"])
        self.execute.assert_awaited_once()
        self.assertEqual(self.execute.await_args.args[0], "vehicle_set_temps")

    async def test_mismatching_setpoint_with_ac_off_reports_both_facts_without_starting(self):
        self.climate.update(driver_temp_setting=21.5, passenger_temp_setting=21.5, is_climate_on=False)
        result = await actions.route_direct("climate", "车内空调21.5度，设置成23度")
        self.assertTrue(result["ok"])
        self.assertFalse(result["state_verified"])
        self.assertIs(result["is_climate_on"], False)
        self.assertIn("尚未读到一致", result["message"])
        self.assertIn("空调当前未启动", result["message"])
        self.execute.assert_awaited_once()

    async def test_explicit_start_request_and_off_readback_does_not_claim_no_start_was_requested(self):
        self.climate.update(driver_temp_setting=23, passenger_temp_setting=23, is_climate_on=False)
        result = await actions.route_direct("climate", "打开空调并帮我把温度调到23度")
        self.assertTrue(result["state_verified"])
        self.assertIs(result["is_climate_on"], False)
        self.assertIn("尚未确认开启成功", result["message"])
        self.assertNotIn("没有主动开机", result["message"])
        self.assertEqual([call.args[0] for call in self.execute.await_args_list],
                         ["vehicle_auto_conditioning_start", "vehicle_set_temps"])

    async def test_readback_timeout_is_not_reported_as_verified(self):
        self.read_climate.side_effect = asyncio.TimeoutError()
        result = await actions.route_direct("climate", "把温度调到23度")
        self.assertTrue(result["ok"], "command acknowledgment remains available")
        self.assertFalse(result["state_verified"])
        self.execute.assert_awaited_once()

    async def test_single_zone_preserves_other_current_setting(self):
        result = await actions.route_direct("climate", "把主驾温度调到22度")
        self.assertTrue(result["ok"])
        self.assertEqual(self.execute.await_args.args[1], {"driver_temp": 22, "passenger_temp": 24})
        self.assertEqual(self.read_climate.await_count, 2, "one prerequisite read and one readback")

    async def test_passenger_zone_preserves_driver_current_setting(self):
        await actions.route_direct("climate", "副驾温度调到25度")
        self.assertEqual(self.execute.await_args.args[1], {"passenger_temp": 25, "driver_temp": 23})

    async def test_polite_single_zone_half_degree_request_preserves_the_other_zone(self):
        for phrase, expected in (("主驾空调帮我调到二十二度半", {"driver_temp": 22.5, "passenger_temp": 24}),
                                 ("帮我把副驾驶座的温度设定为二十三度半", {"passenger_temp": 23.5, "driver_temp": 23})):
            with self.subTest(phrase=phrase):
                self.execute.reset_mock()
                self.read_climate.reset_mock()
                result = await actions.route_direct("climate", phrase)
                self.assertTrue(result["ok"])
                self.execute.assert_awaited_once()
                self.assertEqual(self.execute.await_args.args[1], expected)
                self.assertEqual(self.read_climate.await_count, 2)

    async def test_missing_other_zone_setting_refuses_write(self):
        self.climate.pop("passenger_temp_setting")
        result = await actions.route_direct("climate", "把主驾温度调到22度")
        self.assertFalse(result["ok"])
        self.assertIn("另一侧", result["error"])
        self.execute.assert_not_awaited()

    async def test_different_explicit_zones_keep_their_values(self):
        result = await actions.route_direct("climate", "主驾22度和副驾25度")
        self.assertTrue(result["ok"])
        self.assertEqual(self.execute.await_args.args[1], {"driver_temp": 22, "passenger_temp": 25})
        self.read_climate.assert_awaited_once()

    async def test_invalid_target_temperature_never_sends_control(self):
        for value in ("14", "29", "23.1"):
            with self.subTest(value=value):
                result = await actions.route_direct("climate", "把温度调到" + value + "度")
                self.assertFalse(result["ok"])
                self.execute.assert_not_awaited()

    async def test_unsupported_window_or_door_request_never_expands_to_all(self):
        for phrase in ("打开左侧车窗", "关闭右侧车窗，保持左侧车窗打开通风", "把车窗打开一半",
                       "把车窗降下百分之二十", "打开左侧侧门", "打开左前门", "推开右后车门"):
            with self.subTest(phrase=phrase):
                result = await actions.route_direct("body", phrase)
                self.assertIsNotNone(result)
                self.assertFalse(result["ok"])
                self.execute.assert_not_awaited()
                self.read_position.assert_not_awaited()

    async def test_all_window_vent_is_explicit_and_never_requests_location(self):
        result = await actions.route_direct("body", "让所有车窗通风")
        self.assertTrue(result["ok"])
        self.assertEqual(self.execute.await_args.args[:2], ("vehicle_window_control", {"command": "vent"}))
        self.read_position.assert_not_awaited()

    async def test_close_all_windows_requires_fresh_user_location_not_car_location(self):
        provider = AsyncMock(return_value={"lat": 31.12345, "lon": 121.54321, "accuracy": 5})
        actions.location_provider.set(provider)
        result = await actions.route_direct("body", "关闭全部车窗")
        self.assertTrue(result["ok"])
        provider.assert_awaited_once_with()
        self.assertEqual(self.execute.await_args.args[:2], ("vehicle_window_control", {"command": "close", "lat": 31.12345, "lon": 121.54321}))
        self.read_position.assert_not_awaited()
        self.assertEqual(result["executed"][0]["args"], {"command": "close"})
        self.assertNotIn("31.12345", str(self.emit.await_args_list))
        self.assertNotIn("121.54321", str(self.emit.await_args_list))

    async def test_unavailable_or_invalid_user_location_refuses_close(self):
        for point in (None, {}, {"lat": 91, "lon": 120}, {"lat": 30, "lon": float("nan")}, {"lat": True, "lon": 120}):
            with self.subTest(point=point):
                actions.location_provider.set(AsyncMock(return_value=point))
                result = await actions.route_direct("body", "关闭全部车窗")
                self.assertFalse(result["ok"])
                self.execute.assert_not_awaited()
                self.read_position.assert_not_awaited()

    async def test_sensitive_actions_delegate_confirmation_and_keep_context(self):
        self.execute.return_value = {"ok": False, "confirmation_required": True, "message": "确认执行 123456"}
        for phrase, endpoint in (("解锁车辆", "vehicle_door_unlock"), ("打开前备箱", "vehicle_actuate_trunk")):
            with self.subTest(phrase=phrase):
                self.execute.reset_mock()
                result = await actions.route_direct("body", phrase, context_id="my_session")
                self.assertFalse(result["ok"])
                self.assertTrue(result["confirmation_required"])
                self.assertEqual(self.execute.await_args.args[0], endpoint)
                self.assertEqual(self.execute.await_args.kwargs, {"context_id": "my_session", "request_intent": phrase})
                self.execute.assert_awaited_once()

    async def test_query_categories_cannot_directly_execute_a_mutation(self):
        for category in ("queries", "account"):
            for phrase in ("把温度调到23度", "打开空调", "解锁车辆", "关闭全部车窗"):
                with self.subTest(category=category, phrase=phrase):
                    self.assertIsNone(await actions.route_direct(category, phrase))
        self.execute.assert_not_awaited()

    async def test_status_question_cannot_become_a_set_command(self):
        result = await actions.route_direct("climate", "确认车内温度设置是否已调到23度")
        self.assertTrue(result["ok"])
        self.read_climate.assert_awaited_once()
        self.execute.assert_not_awaited()

    async def test_unsupported_query_never_changes_vehicle_settings(self):
        for phrase in ("查询车辆电池健康状态", "查询车辆FSD订阅状态"):
            result = await actions.route_direct("queries", phrase)
            self.assertFalse(result["ok"])
            self.execute.assert_not_awaited()

    async def test_location_query_refuses_cached_coordinates_and_battery_read_omits_location(self):
        self.read_position.return_value = {"data_source": "cached", "battery_level": 53,
                                           "lat": 30, "lon": 120, "battery_updated_at": "yesterday"}
        result = await actions.route_direct("queries", "查一下车辆位置")
        self.assertFalse(result["ok"])
        result = await actions.route_direct("queries", "查一下车辆电量")
        self.assertTrue(result["ok"])
        data = result["executed"][0]["result"]
        self.assertEqual(data["data_source"], "cached")
        self.assertEqual(data["battery_updated_at"], "yesterday")
        self.assertNotIn("lat", data)
        self.assertNotIn("lon", data)
        self.execute.assert_not_awaited()

    async def test_charge_tires_and_body_queries_only_call_their_data_group(self):
        samples = [("查一下当前车辆充电状态", "charge_state", "charging_state", "Charging"),
                   ("查询车辆胎压", "vehicle_state", "tpms_pressure_fl", 2.9),
                   ("查看车门和车窗状态", "vehicle_state", "locked", False)]
        for phrase, group, key, value in samples:
            with self.subTest(phrase=phrase):
                self.read_data.return_value = {group: {key: value}}
                result = await actions.route_direct("queries", phrase)
                self.assertTrue(result["ok"])
                self.read_data.assert_awaited_with("vehicle_data?endpoints=" + group)
                self.assertEqual(result["executed"][0]["result"][group][key], value)
        self.execute.assert_not_awaited()

    async def test_offline_climate_announces_timestamp_and_never_verifies_a_command_from_cache(self):
        from app.services.live_turns import spoken_read
        self.read_climate.side_effect = actions.tesla.TeslaAPIError("休眠", 408)
        self.read_data.return_value = {"climate_state": {"inside_temp":19.3, "driver_temp_setting":23,
                                                         "timestamp":1704067200000, "unrelated":"private"}}
        result = await actions.read_vehicle("climate")
        data = result["executed"][0]["result"]
        self.assertEqual(data["data_source"], "cached")
        self.assertNotIn("unrelated", data["climate_state"])
        spoken = spoken_read("climate", "车内温度", result)
        for term in ("上次记录", "1月1日8点00分", "19.3度"):
            self.assertIn(term, spoken)
        self.assertLess(spoken.index("19.3度"), spoken.index("1月1日"))
        self.assertIn("实时值未知", spoken)
        check = await actions.route_direct("climate", "把车内温度调到23度")
        self.assertFalse(check["state_verified"])
        self.read_data.assert_awaited_once_with("vehicle_data_cached")

    async def test_missing_snapshot_time_or_auth_rejection_cannot_be_a_current_temperature(self):
        self.read_data.return_value = {"climate_state": {"inside_temp":19.3}}
        for status in (408, 401, 403):
            self.read_climate.side_effect = actions.tesla.TeslaAPIError("不可用", status)
            result = await actions.read_vehicle("climate")
            self.assertFalse(result["ok"])
            self.assertEqual(result["executed"], [])
        self.read_data.assert_awaited_once_with("vehicle_data_cached")
        self.execute.assert_not_awaited()

    async def test_deleting_data_and_changing_pin_have_no_direct_shortcut(self):
        for phrase in ("删除车辆全部用户数据", "把驾驶PIN改成1234", "清除限速PIN"):
            self.assertIsNone(await actions.route_direct("vehicle", phrase))
        self.execute.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
