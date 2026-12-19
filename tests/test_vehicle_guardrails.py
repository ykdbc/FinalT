import asyncio
import unittest
from unittest.mock import AsyncMock, patch


class VehicleGuardrailsTests(unittest.TestCase):
    def test_send_planned_trip_falls_back_to_navigate_place_when_destination_given(self):
        from app.services import trip_planner

        mock_nav = AsyncMock(return_value={"ok": True, "destination": "西湖景区"})
        with patch("app.services.trip_planner.nav.route_ai_navigation", mock_nav):
            res = asyncio.run(trip_planner.send_planned_trip(
                "发", "ctx-public-fallback", destination="西湖景区", region="杭州市"
            ))
        self.assertTrue(res["ok"])
        self.assertEqual(res["destination"], "西湖景区")
        mock_nav.assert_awaited_once()
        kwargs = mock_nav.call_args.kwargs
        self.assertEqual(kwargs["mode"], "navigate")
        self.assertEqual(kwargs["query"], "西湖景区")
        self.assertEqual(kwargs["region"], "杭州市")

    def test_router_tool_descriptions_restrict_unsupported_actions(self):
        from app.services.router_engine import CATEGORY_SCHEMAS

        flash = next(t for t in CATEGORY_SCHEMAS["body"] if t["function"]["name"] == "flash_lights")
        window = next(t for t in CATEGORY_SCHEMAS["body"] if t["function"]["name"] == "window_control")
        ac_stop = next(t for t in CATEGORY_SCHEMAS["climate"] if t["function"]["name"] == "auto_conditioning_stop")
        self.assertIn("仅限闪灯寻车", flash["function"]["description"])
        self.assertIn("四窗同时", window["function"]["description"])
        self.assertIn("全车空调", ac_stop["function"]["description"])

    def test_tesla_api_boundary_guide_attached_to_live_and_backend(self):
        from app.api import live_ws

        guide = live_ws.TESLA_API_BOUNDARY_GUIDE
        for token in (
            "全车空调", "四窗同时", "闪灯寻车", "全车上锁/解锁",
            "按歌名/歌手点播", "取消当前导航", "雨刮", "后视镜", "座椅前后",
        ):
            self.assertIn(token, guide)
        self.assertIn(guide, live_ws.CONVERSATION_INSTRUCTIONS)
        self.assertIn(guide, live_ws.BACKEND_INSTRUCTIONS)

    def test_checkup_encodes_endpoints_and_reverse_geocodes_location(self):
        from app.services import voice_actions

        mock_get_data = AsyncMock(return_value={
            "charge_state": {"battery_level": 60, "battery_range": 164.6, "charging_state": "Disconnected"},
            "vehicle_state": {"locked": True},
            "drive_state": {"shift_state": "P", "latitude": 30.620011, "longitude": 119.68},
        })
        mock_weather = AsyncMock(return_value={"condition": "中雪", "temperature_c": 1.1, "driving_impact": "路面湿滑"})
        mock_geo = AsyncMock(return_value={"address": "浙江省湖州市安吉县丰华路", "city": "湖州市", "district": "安吉县", "landmark": "凯承恒隆府内"})
        with patch("app.services.voice_actions.tesla.get_data", mock_get_data), \
             patch("app.services.voice_actions._fetch_local_weather", mock_weather), \
             patch("app.services.voice_actions._reverse_geocode", mock_geo):
            res = asyncio.run(voice_actions._read_checkup())
        called_ep = mock_get_data.call_args.args[0]
        self.assertIn("%3B", called_ep)
        self.assertNotIn(";", called_ep)
        self.assertTrue(res["security"]["locked"])
        self.assertEqual(res["weather"]["condition"], "中雪")
        self.assertEqual(res["location"]["address"], "浙江省湖州市安吉县丰华路")

        mock_loc = AsyncMock(return_value={"lat": 30.620011, "lon": 119.68, "data_source": "live"})
        with patch("app.services.voice_actions.tesla.get_location_and_battery", mock_loc), \
             patch("app.services.voice_actions._reverse_geocode", mock_geo):
            loc_res = asyncio.run(voice_actions.read_vehicle("location"))
        self.assertTrue(loc_res["ok"])
        loc_data = loc_res["executed"][0]["result"]
        self.assertEqual(loc_data["address"], "浙江省湖州市安吉县丰华路")
        self.assertNotIn("lat", loc_data)
        self.assertNotIn("lon", loc_data)

    def test_checkup_fast_report_formats_cleanly(self):
        from app.services.live_backend import _format_checkup_report

        spoken = _format_checkup_report({
            "alerts": [],
            "security": {"locked": True, "parked_or_locked": True, "open_items": []},
            "location": {"address": "浙江省湖州市安吉县丰华路"},
            "weather": {"condition": "中雪", "temperature_c": 1.1, "driving_impact": "注意路面湿滑"},
            "battery": {"battery_level": 60, "battery_range_km": 264.9, "is_charging": False},
        })
        self.assertIn("已上锁", spoken)
        self.assertIn("安吉县丰华路", spoken)
        self.assertIn("中雪", spoken)
        self.assertIn("60%", spoken)


if __name__ == "__main__":
    unittest.main()
