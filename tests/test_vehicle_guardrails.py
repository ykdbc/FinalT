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


if __name__ == "__main__":
    unittest.main()
