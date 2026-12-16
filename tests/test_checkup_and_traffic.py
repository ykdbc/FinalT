import os
import time
import unittest
from unittest.mock import AsyncMock, patch

from app.services import driving_map, navigation_session as nav, tesla, voice_actions


class VehicleCheckupTests(unittest.IsolatedAsyncioTestCase):
    async def test_checkup_reports_alerts_weather_and_battery(self):
        fake_vehicle = {
            "charge_state": {"battery_level": 68, "battery_range": 200.0, "charging_state": "Disconnected"},
            "vehicle_state": {
                "tpms_pressure_fl": 2.1,
                "tpms_soft_warning_fl": True,
                "tpms_pressure_fr": 2.9,
                "rt": 1,
            },
            "drive_state": {"latitude": 30.25, "longitude": 120.16},
        }
        fake_weather = {
            "condition": "小雨",
            "temperature_c": 14.5,
            "wind_kmh": 12.0,
            "precipitation_mm": 1.2,
            "visibility_m": 8000,
            "driving_impact": "路面湿滑，建议降低车速、拉大跟车距离，注意积水打滑",
        }
        with patch.object(tesla, "get_data", AsyncMock(return_value=fake_vehicle)):
            with patch.object(voice_actions, "_fetch_local_weather", AsyncMock(return_value=fake_weather)):
                res = await voice_actions.read_vehicle("checkup")
        self.assertTrue(res["ok"])
        data = res["executed"][0]["result"]
        self.assertTrue(data["has_alerts"])
        self.assertTrue(any("胎压偏低" in a for a in data["alerts"]))
        self.assertTrue(any("后备箱" in a for a in data["alerts"]))
        self.assertEqual(data["weather"]["condition"], "小雨")
        self.assertEqual(data["battery"]["battery_level"], 68)
        self.assertAlmostEqual(data["battery"]["battery_range_km"], 321.9, places=1)

    async def test_checkup_skips_alerts_when_normal(self):
        fake_vehicle = {
            "charge_state": {
                "battery_level": 80,
                "battery_range": 250.0,
                "charging_state": "Charging",
                "charger_power": 11,
                "charge_limit_soc": 90,
                "minutes_to_full_charge": 45,
            },
            "vehicle_state": {
                "locked": True,
                "tpms_pressure_fl": 2.9, "tpms_pressure_fr": 2.9,
                "tpms_pressure_rl": 2.9, "tpms_pressure_rr": 2.9,
            },
            "drive_state": {"latitude": 30.25, "longitude": 120.16, "shift_state": "P"},
        }
        with patch.object(tesla, "get_data", AsyncMock(return_value=fake_vehicle)):
            with patch.object(voice_actions, "_fetch_local_weather", AsyncMock(return_value=None)):
                res = await voice_actions.read_vehicle("checkup")
        self.assertTrue(res["ok"])
        data = res["executed"][0]["result"]
        self.assertFalse(data["has_alerts"])
        self.assertEqual(data["alerts"], [])
        self.assertTrue(data["security"]["locked"])
        self.assertTrue(data["security"]["all_doors_closed"])
        self.assertTrue(data["security"]["all_trunks_closed"])
        self.assertTrue(data["security"]["all_windows_closed"])
        self.assertTrue(data["battery"]["is_charging"])
        self.assertEqual(data["battery"]["charger_power_kw"], 11)
        self.assertEqual(data["battery"]["minutes_to_full_charge"], 45)


class TrafficSummaryAndMidtripTests(unittest.IsolatedAsyncioTestCase):
    def test_summarize_route_traffic_congested_and_smooth(self):
        congested = driving_map.summarize_route_traffic({
            "duration": 1800,
            "distance": 15200,
            "steps": [
                {"road_name": "中河高架路", "traffic_condition": [{"status": 3, "distance": 1400}]},
                {"road_name": "平海路", "traffic_condition": [{"status": 1, "distance": 800}]},
            ],
        })
        self.assertIn("中河高架路", congested["summary"])
        self.assertIn("拥堵", congested["summary"])

        smooth = driving_map.summarize_route_traffic({
            "duration": 900,
            "distance": 8000,
            "steps": [{"road_name": "文三路", "traffic_condition": [{"status": 1, "distance": 8000}]}],
        })
        self.assertIn("基本畅通", smooth["summary"])

    async def test_check_active_trip_traffic_triggers_only_when_driving_en_route(self):
        ctx = "midtrip-ctx"
        nav._attempts[ctx] = nav.Attempt((("Apple 西湖", 30.255, 120.162),), time.monotonic(), status="accepted", accepted=1)
        self.addCleanup(nav._attempts.pop, ctx, None)
        with patch.dict(os.environ, {"BAIDU_MAP_AK": "test-ak", "TESLA_VIN": "TESTVIN12345678901"}):
            # Driving and ~5km away -> returns traffic tip
            driving_resp = {"response": {"drive_state": {"shift_state": "D", "speed": 45, "latitude": 30.21, "longitude": 120.16}}}
            with patch.object(tesla, "request_endpoint", AsyncMock(return_value=driving_resp)):
                with patch.object(driving_map, "driving_traffic", AsyncMock(return_value={"summary": "预计耗时约 15 分钟（5.0 公里），当前沿途路况基本畅通"})):
                    tip = await nav.check_active_trip_traffic(ctx)
            self.assertIsNotNone(tip)
            self.assertIn("Apple 西湖", tip)
            self.assertIn("基本畅通", tip)

            # Parked -> returns None
            parked_resp = {"response": {"drive_state": {"shift_state": "P", "speed": 0, "latitude": 30.21, "longitude": 120.16}}}
            with patch.object(tesla, "request_endpoint", AsyncMock(return_value=parked_resp)):
                tip2 = await nav.check_active_trip_traffic(ctx)
            self.assertIsNone(tip2)


if __name__ == "__main__":
    unittest.main()
