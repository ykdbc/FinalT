"""Exercise Live arguments through map HTTP, model selection and the Tesla boundary."""
import json
import os
import time
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services import navigation_session as nav, tesla
from app.services.live_turns import LiveTurns, Turn

Client = httpx.AsyncClient


def row(name, n, area="安吉县", tag="内部楼栋"):
    return dict(name=name, uid=str(n), city="湖州市", district=area, province="浙江省", tag=tag,
                address="示例路", location={"lat":30+n/1000, "lng":120+n/1000})


class MapBridge(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests, self.evidence = [], []
        self.suggestions = [row("中心公交站", 1, tag="公交车站"), row("大楼内餐厅", 2, tag="餐饮")]
        self.regional = []
        self.fail = set()
        self.choice = 1
        self.vehicle = AsyncMock(return_value={"lat":30, "lon":120, "data_source":"live"})
        self.command = AsyncMock(return_value={"ok":True,"response":{"result":True}})
        self.live = LiveTurns(AsyncMock(), "bridge")
        nav._attempts.clear()
        self.addCleanup(nav._attempts.clear)
        nav._sessions.clear()
        self.addCleanup(nav._sessions.clear)
        for mock in [
            patch.dict(os.environ, {"BAIDU_MAP_AK":"test", "OPENAI_API_KEY":"test"}, clear=True),
            patch("httpx.AsyncClient", side_effect=lambda **kw: Client(transport=httpx.MockTransport(self.respond), **kw)),
            patch.object(tesla, "get_location_and_battery", self.vehicle),
            patch.object(tesla, "call_command", self.command),
            patch.object(nav.log_bus, "emit", AsyncMock()),
        ]:
            mock.start()
            self.addCleanup(mock.stop)

    def respond(self, req):
        url = req.url
        if url.host == "api.openai.com":
            body = json.loads(req.content)
            self.evidence.append(json.loads(body["messages"][1]["content"]))
            choice = {"index":self.choice, "reason":"测试候选", "send":True}
            return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(choice)}}]})
        self.assertEqual(url.host, "api.map.baidu.com")
        self.requests.append(url)
        if url.path in self.fail:
            raise httpx.ConnectTimeout("test", request=req)
        if url.path == "/reverse_geocoding/v3/":
            return httpx.Response(200,json={"status":0,"result":{"addressComponent":{"city":"湖州市","district":"安吉县"}}})
        self.assertIn(url.path, ("/place/v3/suggestion","/place/v3/region"))
        self.assertEqual(url.params["ret_coordtype"], "gcj02ll")
        records = self.suggestions if url.path.endswith("suggestion") else self.regional
        return httpx.Response(200,json={"status":0,"results":records})

    async def call(self, raw, **args):
        turn = self.live.current = Turn(self.live.current.number+1, text=raw, updated=time.monotonic())
        return await self.live.route(AsyncMock(), "bridge", "navigate_place", "", turn, tool_args=args)

    async def test_building_outside_original_top_five_uses_actual_baidu_point_once(self):
        self.suggestions += [row("候选"+str(n),n) for n in range(3,9)]
        self.suggestions += [row("安吉财富中心-6B号楼",9)]
        self.regional = [row("安吉财富中心-6B号楼",9),row("财富中心6B",10,area="德清县")]
        self.choice = 9
        result = await self.call("嗯，我现在想去财富中心6B，帮我设置一个导航发送到车机",mode="navigate",query="财富中心6B")
        self.assertTrue(result["navigation_sent"],result)
        self.assertEqual(len(self.evidence),1)
        self.assertEqual(len(self.evidence[0]["options"]),9)
        self.assertEqual(self.evidence[0]["options"][8]["tag"],"内部楼栋")
        self.assertNotIn("lat", self.evidence[0]["options"][8])
        self.assertEqual(self.command.await_args.args,("navigation_gps_request",{"lat":30.009,"lon":120.009,"order":1}))
        self.command.assert_awaited_once()
        by_path = {u.path:u.params for u in self.requests}
        self.assertEqual(by_path["/place/v3/suggestion"]["region"],"湖州市")
        self.assertIn("location",by_path["/place/v3/suggestion"])
        self.assertEqual(by_path["/place/v3/region"]["region"],"安吉县")

    async def test_explicit_region_no_location_other_index_survives_outage(self):
        self.fail.add("/place/v3/region")
        self.suggestions = [row("错区",1),row("北门·乙座",2,area="德清县")]
        result = await self.call("去德清县北门乙座",mode="navigate",query="北门乙座",region="德清县")
        self.assertEqual(result["destination"], "北门·乙座")
        self.assertTrue(result["navigation_sent"])
        self.vehicle.assert_not_awaited()
        self.assertTrue(all("location" not in u.params for u in self.requests))

    async def test_city_and_poi_combined_in_query_preserves_both_searches(self):
        self.suggestions = [row("其他机构", 1)]
        self.regional = [row("湖州博物馆", 2)]
        self.choice = 2
        result = await self.call("去湖州博物馆",mode="navigate",query="湖州博物馆",region="浙江省湖州市")
        self.assertEqual(result["destination"], "湖州博物馆")
        self.assertEqual({u.params["query"] for u in self.requests}, {"湖州博物馆", "博物馆"})
        self.assertEqual(len(self.evidence[0]["options"]), 2)
        self.vehicle.assert_not_awaited()

    async def test_poi_with_administrative_suffix_or_weather_in_name(self):
        for name in ("山顶风景区", "气象大学天气研究中心", "大学东校区", "江边小区"):
            self.suggestions = [row(name,1 + len(self.requests))]
            result = await self.call("送我到"+name,mode="navigate",query=name,region="安吉县")
            self.assertEqual(result["destination"], name)
            self.assertEqual(self.requests[-1].params["query"],name)
        self.vehicle.assert_not_awaited()

    async def test_current_district_and_spoken_parent_area_survive_a_followup(self):
        self.suggestions = [row("北部服务区",1)]
        await self.call("搜北部服务区",mode="search",query="北部服务区")
        self.assertEqual(nav._sessions["bridge"]["region"],"安吉县")
        before = len(self.requests)
        result = await self.call("去安吉的第一家",mode="select",index=1,region="浙江省湖州市安吉县")
        self.assertTrue(result["navigation_sent"],result)
        self.assertEqual(len(self.requests),before)
        self.assertEqual(self.evidence[0]["region"], "安吉县")
        self.assertEqual(self.evidence[0]["requested_region"], "浙江省湖州市安吉县")
        self.command.assert_awaited_once()

    async def test_decides_between_similar_places_without_a_second_user_turn(self):
        self.suggestions = [row("科创园北门",1),row("科创园南门",2)]
        self.choice = 2
        result = await self.call("带我去科创园入口",mode="navigate",query="科创园入口")
        self.assertTrue(result["navigation_sent"],result)
        self.assertFalse(result.get("requires_selection"))
        self.assertEqual(result["destination"],"科创园南门")
        self.command.assert_awaited_once()

    async def test_preview_only_when_asked_then_can_explicitly_refer_to_an_item(self):
        self.suggestions = [row("科创园北门",1),row("科创园南门",2)]
        result = await self.call("先查一下科创园有哪些入口，不导航",mode="search",query="科创园入口")
        self.assertTrue(result["preview_only"])
        self.assertFalse(result["requires_selection"])
        self.command.assert_not_awaited()
        count = len(self.requests)
        self.choice = 2
        sent = await self.call("去南门",mode="select",index=2)
        self.assertTrue(sent["navigation_sent"])
        self.assertEqual(sent["destination"],"科创园南门")
        self.assertEqual(len(self.requests), count)
        self.command.assert_awaited_once()

    async def test_both_services_failing_is_not_an_empty_search(self):
        self.fail.update({"/place/v3/region","/place/v3/suggestion"})
        result = await self.call("去文创园",mode="navigate",query="文创园")
        self.assertIn("不可用",result["error"])
        self.command.assert_not_awaited()
