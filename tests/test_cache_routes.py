"""Exercise voice and Fleet routing with the real cache logic and fake I/O."""
import os
import unittest
from unittest.mock import AsyncMock, patch

from app.services import fleet_cache, tesla, tesla_fleet, voice_actions


class CacheRoutes(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for p in (
            patch.dict(os.environ, {"FLEET_CACHE_DSN": "unused", "TESLA_VIN": "test-car",
                                    "TESLA_ACCESS_TOKEN": "test-access", "TESLA_CLIENT_ID": "test-app"}),
            patch.object(voice_actions.log_bus, "emit", AsyncMock()),
            patch.object(tesla, "request_endpoint", AsyncMock(side_effect=AssertionError("no HTTP in tests"))),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.connect = AsyncMock(side_effect=RuntimeError("DB unavailable"))
        p = patch.object(fleet_cache, "_connect", self.connect)
        p.start()
        self.addCleanup(p.stop)

    def test_config_phrases_are_read_only_and_narrow(self):
        for text in ("查询车辆配置", "我的车是什么颜色？", "查一下轮毂配置", "我的车是什么车型"):
            self.assertEqual(voice_actions.read_kind(text), "config")
        for text in ("我的车是什么颜色并打开空调", "不要查车辆配置", "是什么颜色", "查询我的车的电池健康度"):
            self.assertIsNone(voice_actions.read_kind(text))

    async def test_config_projects_only_static_fields_when_database_down(self):
        data = {"vehicle_config": {"car_type": "model3", "vin": "test-car", "latitude": 1},
                "drive_state": {"longitude": 10}, "charge_state": {"battery_level": 60}}
        with patch.object(tesla, "get_data", AsyncMock(return_value=data)) as get:
            result = await voice_actions.route_direct("queries", "我的车是什么颜色")
        get.assert_awaited_once_with("vehicle_data?endpoints=vehicle_config")
        reply = result["executed"][0]["result"]
        self.assertEqual(reply["cache"]["status"], "unavailable")
        self.assertEqual(reply["response"], {"vehicle_config": {"car_type": "model3"}})
        self.assertNotIn("test-car", str(result))

    async def test_refresh_never_reads_old_row_or_snapshot(self):
        self.connect.side_effect = None
        self.connect.return_value = AsyncMock()
        with patch.object(tesla, "get_data", AsyncMock(return_value={"vehicle_config": {"wheel_type": "Aero"}})) as get:
            result = await voice_actions.route_direct("queries", "重新查询车辆配置")
        get.assert_awaited_once_with("vehicle_data?endpoints=vehicle_config")
        sql = self.connect.return_value.execute
        self.assertEqual(sql.await_count, 1)
        self.assertTrue(sql.await_args.args[0].startswith("INSERT"))
        self.assertEqual(result["executed"][0]["result"]["cache"]["status"], "refresh")

    async def test_absent_config_does_not_turn_into_fake_success(self):
        with patch.object(tesla, "get_data", AsyncMock(return_value={})) as get:
            result = await voice_actions.route_direct("queries", "查询车辆配置")
        self.assertFalse(result["ok"])
        self.assertEqual(get.await_count, 1)

    async def test_recorded_version_never_claims_to_be_current(self):
        raw = {"vehicle_state": {"car_version": "2025.32.1 abcdef123", "timestamp": 1700000000000,
                                 "vehicle_name": "private", "locked": False}}
        with patch.object(tesla, "get_data", AsyncMock(return_value=raw)) as get:
            result = await voice_actions.route_direct("queries", "上次记录的车机软件版本是多少？")
        get.assert_awaited_once_with("vehicle_data_cached")
        item = result["executed"][0]["result"]
        self.assertEqual(item["response"], {"car_version": "2025.32.1", "timestamp": 1700000000000})
        self.assertEqual(item["cache"]["ttl_seconds"], 3600)
        self.assertIn("上次记录", item["message"])
        self.assertEqual(item["recorded_at"], "2023-11-15T06:13:20+08:00")
        self.assertIsNone(voice_actions.read_kind("当前车机软件版本是多少"))
        self.assertEqual(voice_actions.read_kind("重新查询上次记录的车机版本"), "firmware_refresh")

    async def test_unusable_firmware_or_timestamp_is_never_cached(self):
        for version, stamp in [("2025.4", None), ("car test", 1700000000000), ("2025.1", 9000000000000)]:
            with patch.object(tesla, "get_data", AsyncMock(return_value={
                    "vehicle_state": {"car_version": version, "timestamp": stamp}})):
                self.assertFalse((await voice_actions.read_vehicle("firmware_record"))["ok"])

    async def test_query_scope_and_controls_skip_database(self):
        with patch.object(tesla_fleet, "_execute_validated", AsyncMock(return_value={"ok": True})) as fn:
            await tesla_fleet.execute("vehicle_specs", {}, request_intent="查询销售规格和可用的电池估计")
            await tesla_fleet.execute("vehicle_flash_lights", {})
        self.assertEqual(fn.await_count, 2)
        self.connect.assert_not_awaited()

    async def test_options_and_explicit_static_specs_use_cache_after_validation(self):
        reply = {"ok": True, "data_source": "tesla_api", "response": {
            "model": "Model Y", "options": ["ABCD", "not a product code"], "batterySoH": 95}}
        with patch.object(tesla_fleet, "_execute_validated", AsyncMock(return_value=reply)), \
                patch.object(tesla, "_partner_token", AsyncMock(return_value="app-grant")), \
                patch.object(tesla, "current_partner_grant", return_value="app-grant"):
            for name, phrase in [("vehicle_options", "查询车辆选装配置"), ("vehicle_specs", "只查销售规格")]:
                result = await tesla_fleet.execute(name, {}, request_intent=phrase)
                self.assertEqual(result["response"], {"model": "Model Y", "options": ["ABCD"]})
                self.assertTrue(result["partial_response"])
        self.assertEqual(self.connect.await_count, 2)
