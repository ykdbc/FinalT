from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import httpx

from app.services import baidu_map
from app.services.errors import ServiceError


RealClient = httpx.AsyncClient


def poi(name="Apple Store", city="杭州市", area="上城区", province="浙江省"):
    return {"name": name, "province": province, "city": city, "area": area,
            "address": province + city + area + "示例路 1 号",
            "location": {"lat": 30.25, "lng": 120.16},
            "detail_info": {"overall_rating": 4.8}}


class BaiduDestinationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests = []
        self.env = patch.dict(os.environ, {"BAIDU_MAP_AK": "private-test-ak"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def transport(self, payload=None, handler=None):
        def respond(request):
            self.requests.append(request)
            return handler(request) if handler else httpx.Response(200, json=payload)

        factory = patch.object(baidu_map.httpx, "AsyncClient", side_effect=lambda **kw: RealClient(transport=httpx.MockTransport(respond), **kw))
        factory.start()
        self.addCleanup(factory.stop)

    async def test_device_location_uses_gps_and_nearest_sorts_before_truncation(self):
        places = [dict(poi("咖啡" + str(i)), detail_info={"distance": str(i)}) for i in range(7, 0, -1)]
        self.transport({"status": 0, "results": places})
        result = await baidu_map.search_poi("咖啡", 30.1, 120.1, coord_type=1, nearest=True)
        params = self.requests[0].url.params
        self.assertEqual(params["coord_type"], "1")
        self.assertEqual(params["filter"], "sort_name:distance|sort_rule:1")
        self.assertEqual(params["center"], params["location"])
        self.assertEqual([i["distance_m"] for i in result["pois"]], [1, 2, 3, 4, 5])

    async def test_explicit_city_queries_that_city_without_nearby_bias(self):
        self.transport({"status": 0, "results": [poi()]})
        result = await baidu_map.search_poi("导航到杭州市Apple Store", 30.6, 119.7)
        request = self.requests[0]
        self.assertEqual(request.url.path, "/place/v3/region")
        self.assertEqual(request.url.params["region"], "杭州市")
        self.assertEqual(request.url.params["region_limit"], "true")
        self.assertEqual(request.url.params["query"], "Apple Store")
        self.assertNotIn("location", request.url.params)
        self.assertNotIn("radius", request.url.params)
        self.assertEqual(result["search_mode"], "region")
        self.assertEqual(result["pois"][0]["name"], "Apple Store")

    async def test_county_region_is_preserved_and_strictly_checked(self):
        self.transport({"status": 0, "results": [
            poi("县内店", city="湖州市", area="安吉县"),
            poi("德清同名店", city="湖州市", area="德清县"),
        ]})
        result = await baidu_map.search_poi("浙江省安吉县咖啡", 30.25, 120.16)
        self.assertEqual(self.requests[0].url.params["region"], "浙江省安吉县")
        self.assertEqual(self.requests[0].url.params["query"], "咖啡")
        self.assertEqual([item["name"] for item in result["pois"]], ["县内店"])

    async def test_router_region_and_query_without_city_are_supported(self):
        self.transport({"status": 0, "results": [poi()]})
        result = await baidu_map.search_poi("Apple Store", 30.6, 119.7, region="杭州")
        self.assertEqual(self.requests[0].url.params["region"], "杭州")
        self.assertEqual(len(result["pois"]), 1)

    async def test_compatible_region_prefix_keeps_the_most_specific_area(self):
        self.transport({"status": 0, "results": [poi(city="杭州市", area="西湖区")]})
        for query, region, expected in (("杭州市Apple Store", "浙江省杭州市", "浙江省杭州市"),
                                        ("杭州市西湖区Apple Store", "杭州市", "杭州市西湖区")):
            with self.subTest(query=query):
                result = await baidu_map.search_poi(query, 30.6, 119.7, region=region)
                self.assertEqual(self.requests[-1].url.params["region"], expected)
                self.assertEqual(len(result["pois"]), 1)

    async def test_cross_city_results_cannot_become_navigation_candidates(self):
        self.transport({"status": 0, "results": [poi(city="湖州市", area="安吉县")]})
        result = await baidu_map.search_poi("Apple Store", 30.6, 119.7, region="杭州市")
        self.assertEqual(result["pois"], [])
        self.assertIn("未改为附近或全国搜索", result["message"])
        self.assertEqual(len(self.requests), 1)

    async def test_unrecognized_region_city_suggestions_do_not_fall_back(self):
        self.transport({"status": 0, "result_type": "city_type", "results": [{"name": "杭州市", "num": 7}]})
        result = await baidu_map.search_poi("Apple Store", 30.6, 119.7, region="不存在市")
        self.assertEqual(result["pois"], [])
        self.assertEqual(len(self.requests), 1)

    async def test_city_destination_uses_admin_geocoding_not_same_named_shops(self):
        self.transport({"status": 0, "result": {"level": "区县", "location": {"lat": 30.89, "lng": 119.42}}})
        for query, region in (("广德市区", None), ("广德", "广德市"), ("安排去广德的导航线路", None)):
            with self.subTest(query=query):
                result = await baidu_map.search_poi(query, 30.6, 119.7, region=region)
                self.assertEqual(self.requests[-1].url.path, "/geocoding/v3/")
                self.assertEqual(result["search_mode"], "administrative_destination")
                self.assertEqual(result["pois"][0]["kind"], "administrative_area")
                self.assertIn("行政区中心", result["message"])
                self.assertEqual(self.requests[-1].url.params["ret_coordtype"], "gcj02ll")

    async def test_failed_city_resolution_never_searches_nearby_restaurants(self):
        self.transport({"status": 0, "result": {"level": "餐饮", "location": {"lat": 30.6, "lng": 119.7}}})
        with self.assertRaisesRegex(ServiceError, "不会改为附近同名商店"):
            await baidu_map.search_poi("广德", 30.6, 119.7, region="广德市")
        self.assertEqual(len(self.requests), 1)

    async def test_weather_and_conflicting_regions_fail_before_network(self):
        with patch.object(baidu_map.httpx, "AsyncClient") as client:
            for query in ("今天安吉天气", "继续查询今天浙江省安吉县的天气", "安吉气温"):
                with self.subTest(query=query), self.assertRaisesRegex(ServiceError, "不能使用地点搜索代替天气查询"):
                    await baidu_map.search_poi(query, 30.6, 119.7)
            with self.assertRaisesRegex(ServiceError, "不一致"):
                await baidu_map.search_poi("杭州市Apple Store", 30.6, 119.7, region="湖州市")
            with self.assertRaisesRegex(ServiceError, "全国范围"):
                await baidu_map.search_poi("Apple Store", 30.6, 119.7, region="全国")
            client.assert_not_called()

    async def test_nearby_search_keeps_original_endpoint_and_radius(self):
        self.transport({"status": 0, "results": [poi("广德锅子", city="湖州市", area="安吉县")]})
        result = await baidu_map.search_poi("广德锅子", 30.6, 119.7, 5000)
        request = self.requests[0]
        self.assertEqual(request.url.path, "/place/v2/search")
        self.assertEqual(request.url.params["location"], "30.6,119.7")
        self.assertEqual(request.url.params["radius"], "5000")
        self.assertEqual(result["pois"][0]["name"], "广德锅子")

    async def test_shop_categories_are_not_mistaken_for_administrative_areas(self):
        self.transport({"status": 0, "results": [poi()]})
        for query in ("超市", "大润发超市", "花鸟市场", "城市广场", "去茶山"):
            with self.subTest(query=query):
                await baidu_map.search_poi(query, 30.6, 119.7)
                self.assertEqual(self.requests[-1].url.path, "/place/v2/search")
                self.assertEqual(self.requests[-1].url.params["query"], query)

    async def test_region_coordinates_and_schema_are_checked(self):
        missing = poi("missing")
        missing.pop("location")
        invalid = poi("invalid")
        invalid["location"]["lat"] = True
        malformed = poi("malformed")
        malformed["detail_info"] = "invalid"
        self.transport({"status": 0, "results": [missing, invalid, malformed]})
        result = await baidu_map.search_poi("Apple Store", 30.6, 119.7, region="杭州市")
        self.assertEqual([item["name"] for item in result["pois"]], ["malformed"])

    async def test_regional_search_failure_does_not_expose_ak_or_retry_nearby(self):
        def timeout(request):
            raise httpx.ConnectTimeout(str(request.url), request=request)
        self.transport(handler=timeout)
        with self.assertRaisesRegex(ServiceError, "连接失败或请求超时") as error:
            await baidu_map.search_poi("Apple Store", 30.6, 119.7, region="杭州市")
        self.assertNotIn("private-test-ak", str(error.exception))
        self.assertEqual(len(self.requests), 1)


    async def test_nearest_unspecified_radius_covers_3172m_in_one_50km_request(self):
        self.transport({"status": 0, "results": [dict(poi("星巴克(示例店)"), detail_info={"distance": 3172})]})
        result = await baidu_map.search_poi("星巴克", 30.1, 120.1, nearest=True)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0].url.params["radius"], "50000")
        self.assertEqual(self.requests[0].url.params["radius_limit"], "true")
        self.assertEqual(result["pois"][0]["distance_m"], 3172)
        self.assertEqual(result["search_radius_m"], 50000)

    async def test_ordinary_unspecified_radius_covers_3172m_in_one_10km_request(self):
        self.transport({"status": 0, "results": [dict(poi("星巴克"), detail_info={"distance": 3172})]})
        result = await baidu_map.search_poi("星巴克", 30.1, 120.1)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0].url.params["radius"], "10000")
        self.assertEqual(result["pois"][0]["distance_m"], 3172)

    async def test_explicit_radius_is_never_expanded_and_outside_result_is_rejected(self):
        self.transport({"status": 0, "results": [dict(poi("星巴克"), detail_info={"distance": 3172})]})
        result = await baidu_map.search_poi("星巴克", 30.1, 120.1, radius=3000, nearest=True)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0].url.params["radius"], "3000")
        self.assertEqual(result["pois"], [])

    async def test_nearest_fuzzy_unrelated_brand_cannot_replace_requested_brand(self):
        self.transport({"status": 0, "results": [
            dict(poi("瑞幸咖啡"), detail_info={"distance": 100}),
            dict(poi("星巴克(示例店)"), detail_info={"distance": 3172}),
        ]})
        result = await baidu_map.search_poi("星巴克", 30.1, 120.1, nearest=True)
        self.assertEqual([item["name"] for item in result["pois"]], ["星巴克(示例店)"])

    async def test_category_query_can_use_provider_category_evidence(self):
        self.transport({"status": 0, "results": [
            dict(poi("星巴克"), detail_info={"distance": 100, "tag": "美食;咖啡厅"}),
            dict(poi("水果店"), detail_info={"distance": 10, "tag": "购物;水果"}),
        ]})
        result = await baidu_map.search_poi("咖啡", 30.1, 120.1, nearest=True)
        self.assertEqual([item["name"] for item in result["pois"]], ["星巴克"])

    async def test_invalid_structured_radius_fails_without_api_calls(self):
        with patch.object(baidu_map.httpx, "AsyncClient") as client:
            for radius in (0, -1, 50001, True, 1.5):
                with self.subTest(radius=radius), self.assertRaises(ServiceError):
                    await baidu_map.search_poi("星巴克", 30.1, 120.1, radius=radius)
            client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
