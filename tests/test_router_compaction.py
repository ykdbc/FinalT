"""Check the model-only projection without invoking any external services."""
from copy import deepcopy
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services import router_engine as router, tesla_fleet
from app.services.tesla_fleet_catalog import FLEET_ENDPOINTS


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class CompactCatalogTests(unittest.TestCase):
    def test_projection_preserves_all_functions_and_validation_constraints(self):
        original = deepcopy(router.CATEGORY_SCHEMAS)
        for category, group in router.CATEGORY_SCHEMAS.items():
            with self.subTest(category=category):
                tools, instructions = router._model_catalog(group)
                self.assertEqual(len(tools), len(group))
                for old, new in zip(group, tools):
                    before, after = old["function"], new["function"]
                    self.assertEqual(old["type"], new["type"])
                    self.assertEqual(before["name"], after["name"])
                    expected = deepcopy(before["parameters"])
                    if expected["required"] == []:
                        del expected["required"]
                    for key, spec in expected["properties"].items():
                        spec.pop("example", None)
                        if "description" in spec and "description" not in after["parameters"]["properties"][key]:
                            self.assertIn(key + "：" + spec.pop("description"), instructions)
                    self.assertEqual(expected, after["parameters"])
                    if before["name"].startswith("fleet_"):
                        endpoint = FLEET_ENDPOINTS[before["name"][6:]]
                        self.assertIn(endpoint["description_zh"], after["description"])
                        self.assertEqual("（需确认）" in after["description"], endpoint["requires_confirmation"])
                self.assertEqual((tools, instructions), router._model_catalog(group))
        self.assertEqual(original, router.CATEGORY_SCHEMAS)

    def test_common_notes_are_sent_once_and_special_cases_stay_on_tools(self):
        for group, shared in [
            ("vehicle", "省略时使用应用中已配置的 VIN"),
            ("energy", FLEET_ENDPOINTS["energy_products"]["limitations"][0]),
        ]:
            original = router.CATEGORY_SCHEMAS[group]
            tools, instructions = router._model_catalog(original)
            self.assertEqual((instructions + compact_json(tools)).count(shared), 1)
            self.assertLess(len(compact_json(tools)) + len(instructions), len(compact_json(original)))
        by_name = {item["function"]["name"]: item["function"] for item in
                   router._model_catalog(router.CATEGORY_SCHEMAS["vehicle"])[0]}
        self.assertIn("宠物模式", by_name["fleet_vehicle_set_climate_keeper_mode"]["description"])
        self.assertIn("当前明确拒绝执行", by_name["fleet_vehicle_remote_boombox"]["description"])
        self.assertNotEqual(by_name["fleet_vehicle_add_charge_schedule"]["parameters"]["properties"]["id"]["description"],
                            by_name["fleet_vehicle_remove_charge_schedule"]["parameters"]["properties"]["id"]["description"])


class CatalogDispatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests = []
        self.replies = []
        client = httpx.AsyncClient

        def handler(request):
            self.requests.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": self.replies.pop(0)}]})

        for guard in (
            patch.dict(os.environ, {"OPENAI_API_KEY": "offline"}, clear=True),
            patch.object(router.log_bus, "emit", AsyncMock()),
            patch.object(httpx, "AsyncClient", side_effect=lambda **kw: client(transport=httpx.MockTransport(handler), **kw)),
        ):
            guard.start()
            self.addCleanup(guard.stop)

    @staticmethod
    def call(name, **args):
        return {"tool_calls": [{"id": "mock", "type": "function",
                                "function": {"name": name, "arguments": compact_json(args)}}]}

    async def test_followup_keeps_results_and_only_uses_the_read_only_subset(self):
        self.replies = [self.call("fleet_energy_products"), {"content": "完成"}]
        sample = {"ok": True, "response": [{"energy_site_id": 12, "site_name": "一号站点"}]}
        with patch.object(router, "_execute", AsyncMock(return_value=sample)) as execute:
            result = await router.dispatch_category("energy", "查看能源产品", model_only=True)
        self.assertTrue(result["ok"])
        execute.assert_awaited_once()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[0]["tools"], self.requests[1]["tools"])
        expected = [t["function"]["name"] for t in router.CATEGORY_SCHEMAS["energy"]
                    if tesla_fleet.is_query_tool(t["function"]["name"])]
        self.assertEqual([t["function"]["name"] for t in self.requests[0]["tools"]], expected)
        self.assertEqual(self.requests[1]["messages"][-1]["content"], compact_json(sample))

    async def test_invalid_arguments_still_fail_before_execution(self):
        self.replies = [self.call("fleet_vehicle_add_precondition_schedule", precondition_time=1600)]
        with patch.object(router, "_execute", AsyncMock()) as execute:
            result = await router.dispatch_category("vehicle", "设置预热计划", model_only=True)
        self.assertFalse(result["ok"])
        self.assertIn("缺少必填项", result["error"])
        execute.assert_not_awaited()
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(len(self.requests[0]["tools"]), len(router.CATEGORY_SCHEMAS["vehicle"]))
