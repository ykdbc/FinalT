"""Field-test regressions; every integration and planner is a local mock."""
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services import router_engine, tesla, tesla_fleet
from app.services.errors import ServiceError

RealClient = httpx.AsyncClient


def completion(*operations):
    return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": "call-" + str(index), "type": "function", "function": {
            "name": name, "arguments": json.dumps(arguments)}}
        for index, (name, arguments) in enumerate(operations)
    ]}}]}


class FallbackExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "TESLA_VIN": "TESTVIN12345678901"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        # Test the model fallback independently of the deterministic fast path.
        self.direct = patch("app.services.voice_actions.route_direct", AsyncMock(return_value=None))
        self.direct.start()
        self.addCleanup(self.direct.stop)
        self.log = patch.object(router_engine.log_bus, "emit", AsyncMock())
        self.log.start()
        self.addCleanup(self.log.stop)

    def planner(self, *responses):
        self.payloads = []
        sequence = iter(responses)

        def handler(request):
            self.payloads.append(json.loads(request.content))
            return httpx.Response(200, json=next(sequence))

        transport = httpx.MockTransport(handler)
        factory = patch("httpx.AsyncClient", side_effect=lambda **options: RealClient(transport=transport, **options))
        factory.start()
        self.addCleanup(factory.stop)

    async def test_temperature_control_continues_after_read_before_setting(self):
        self.planner(completion(("get_vehicle_climate_state", {})),
                     completion(("set_temps", {"driver_temp": 23, "passenger_temp": 23})))
        with patch.object(tesla, "get_climate_state", AsyncMock(return_value={"climate_state": {"inside_temp": 20.5}})) as read:
            with patch.object(tesla, "call_command", AsyncMock(return_value={"ok": True})) as command:
                result = await router_engine.dispatch_category("climate", "把车内温度从20.5度调到23度")
        self.assertTrue(result["ok"])
        self.assertEqual(len(self.payloads), 2)
        self.assertEqual(read.await_count, 2)  # requested query, then post-write verification
        self.assertFalse(result["state_verified"])
        command.assert_awaited_once_with("set_temps", {"driver_temp": 23, "passenger_temp": 23})

    async def test_read_only_success_cannot_complete_a_control_request(self):
        self.planner(completion(("get_vehicle_climate_state", {})), completion())
        with patch.object(tesla, "get_climate_state", AsyncMock(return_value={"climate_state": {"inside_temp": 20.5}})):
            with patch.object(tesla, "call_command", AsyncMock()) as command:
                result = await router_engine.dispatch_category("climate", "重新设置车内温度到23度")
        self.assertFalse(result["ok"])
        self.assertFalse(result["control_executed"])
        self.assertIn("尚未发送", result["error"])
        command.assert_not_awaited()

    async def test_open_ac_and_set_temperature_executes_both_once_in_order(self):
        self.planner(completion(("set_temps", {"driver_temp": 23, "passenger_temp": 23}),
                                ("auto_conditioning_start", {})))
        with patch.object(tesla, "get_climate_state", AsyncMock(return_value={"climate_state": {}})), \
                patch.object(tesla, "call_command", AsyncMock(return_value={"ok": True})) as command:
            result = await router_engine.dispatch_category("climate", "打开空调并把温度设为23度")
        self.assertTrue(result["ok"])
        self.assertEqual([call.args[0] for call in command.await_args_list], ["set_temps", "auto_conditioning_start"])
        self.assertEqual(len(self.payloads), 1)

    async def test_compound_plan_stops_at_first_failure_without_replay(self):
        self.planner(completion(("set_temps", {"driver_temp": 23, "passenger_temp": 23}),
                                ("auto_conditioning_start", {})))
        with patch.object(tesla, "call_command", AsyncMock(side_effect=ServiceError("执行结果未知，不得直接重试"))) as command:
            result = await router_engine.dispatch_category("climate", "打开空调并把温度设为23度")
        self.assertFalse(result["ok"])
        command.assert_awaited_once()
        self.assertEqual(len(self.payloads), 1)

    async def test_duplicate_control_plan_is_rejected_before_any_mutation(self):
        self.planner(completion(("set_temps", {"driver_temp": 23, "passenger_temp": 23}),
                                ("set_temps", {"driver_temp": 23, "passenger_temp": 23})))
        with patch.object(tesla, "call_command", AsyncMock()) as command:
            result = await router_engine.dispatch_category("climate", "温度设置23度")
        self.assertFalse(result["ok"])
        self.assertIn("重复", result["error"])
        command.assert_not_awaited()

    async def test_compound_distinct_controls_execute_in_order(self):
        self.planner(completion(("door_lock", {}), ("flash_lights", {})))
        with patch.object(tesla, "call_command", AsyncMock(return_value={"ok": True})) as command:
            result = await router_engine.dispatch_category("body", "锁车并闪一下灯")
        self.assertTrue(result["ok"])
        self.assertEqual([c.args[0] for c in command.await_args_list], ["door_lock", "flash_lights"])

    async def test_all_window_vent_executes_directly_without_location_lookup_or_confirmation(self):
        self.planner(completion(("window_control", {"command": "vent"})))
        with patch.object(tesla, "get_location_and_battery", AsyncMock()) as location:
            with patch.object(tesla_fleet, "_execute_validated", AsyncMock(return_value={"ok": True})) as mutation:
                result = await router_engine.dispatch_category("body", "四个车窗一起通风", context_id="window-session")
        self.assertTrue(result["ok"])
        mutation.assert_awaited_once()
        self.assertEqual(mutation.await_args.args[1]["command"], "vent")
        location.assert_not_awaited()

    async def test_window_close_never_injects_vehicle_coordinates_as_user_location(self):
        self.planner(completion(("window_control", {"command": "close"})))
        with patch.object(tesla, "get_location_and_battery", AsyncMock()) as location:
            with patch.object(tesla_fleet, "_execute_validated", AsyncMock()) as mutation:
                result = await router_engine.dispatch_category("body", "关闭所有车窗", context_id="window-session")
        self.assertFalse(result["ok"])
        self.assertIn("用户当前位置", result["error"])
        mutation.assert_not_awaited()
        location.assert_not_awaited()

    async def test_polite_explicit_command_still_executes(self):
        self.planner(completion(("auto_conditioning_start", {})))
        with patch.object(tesla, "call_command", AsyncMock(return_value={"ok": True})) as command:
            result = await router_engine.dispatch_category("climate", "请帮我打开空调")
        self.assertTrue(result["ok"])
        command.assert_awaited_once()

    async def test_out_of_range_temperature_rejected(self):
        self.planner(completion(("set_temps", {"driver_temp": 30, "passenger_temp": 30})))
        with patch.object(tesla, "call_command", AsyncMock()) as command:
            result = await router_engine.dispatch_category("climate", "把车内温度调到30度")
        self.assertFalse(result["ok"])
        command.assert_not_awaited()

    async def test_model_coordinates_cannot_enable_close_without_browser_user_location(self):
        self.planner(completion(("fleet_vehicle_window_control", {"command": "close", "lat": 30.1, "lon": 120.2})))
        with patch.object(tesla_fleet, "execute", AsyncMock()) as fleet:
            result = await router_engine.dispatch_category("vehicle", "关闭所有车窗，车辆位置30.1,120.2", context_id="window-session")
        self.assertFalse(result["ok"])
        self.assertIn("用户当前位置", result["error"])
        fleet.assert_not_awaited()


class DirectFleetExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"TESLA_VIN": "TESTVIN12345678901"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    async def test_door_unlock_executes_directly_without_confirmation_code(self):
        with patch.object(tesla_fleet, "_execute_validated", AsyncMock(return_value={"ok": True})) as execute:
            result = await tesla_fleet.execute("vehicle_door_unlock", {}, context_id="session", request_intent="帮我解锁车辆")
        self.assertTrue(result["ok"])
        self.assertNotIn("confirmation_required", result)
        execute.assert_awaited_once()

    async def test_trunk_executes_directly_without_confirmation_code(self):
        with patch.object(tesla_fleet, "_execute_validated", AsyncMock(return_value={"ok": True})) as execute:
            result = await tesla_fleet.execute(
                "vehicle_actuate_trunk",
                {"which_trunk": "rear"},
                context_id="session",
                request_intent="打开后备箱",
            )
        self.assertTrue(result["ok"])
        execute.assert_awaited_once()
        self.assertEqual(execute.await_args.args[1]["which_trunk"], "rear")

    async def test_direct_execution_redacts_location_and_vin_in_result_while_wire_arguments_stay_intact(self):
        arguments = {"command": "vent", "lat": 30.123456, "lon": 120.654321}
        with patch.object(tesla_fleet, "_execute_validated", AsyncMock(return_value={"ok": True})) as execute:
            result = await tesla_fleet.execute("vehicle_window_control", arguments, context_id="session", request_intent="车窗通风")
        self.assertTrue(result["ok"])
        self.assertEqual(arguments["lat"], 30.123456)
        self.assertEqual(execute.await_args.args[1]["lat"], 30.123456)
        self.assertEqual(execute.await_args.args[1]["vin"], "TESTVIN12345678901")
        self.assertNotIn("30.123456", str(result))
        self.assertNotIn("TESTVIN12345678901", str(result))

    async def test_vehicle_wake_up_waits_for_online(self):
        with patch.object(tesla, "wake_and_wait", AsyncMock(return_value=True)) as wake:
            result = await tesla_fleet.execute("vehicle_wake_up", {}, context_id="session", request_intent="唤醒车辆")
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "online")
        wake.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
