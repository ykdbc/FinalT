"""The Live wire format can shrink without changing accepted tool arguments."""
import unittest

from app.services.live_tools import CORE, DIRECT, LEGACY, ROUTER_TOOLS


def _contract(tool):
    params = tool["parameters"]
    props = params["properties"]
    if "intent" in props:
        props = {**props, "intent": {k: v for k, v in props["intent"].items() if k != "description"}}
    return {**tool, "description": "", "parameters": {
        **params, "properties": props, "required": params.get("required", []),
    }}


class LivePromptCompaction(unittest.TestCase):
    def test_all_tool_contracts_and_order_survive_compaction(self):
        routers = [t for t in LEGACY if t["name"] not in {"climate_router", "media_router"}]
        self.assertEqual([_contract(t) for t in ROUTER_TOOLS], [_contract(t) for t in CORE + routers])

    def test_compaction_keeps_shared_schemas_intact(self):
        wire = {t["name"]: t["parameters"] for t in ROUTER_TOOLS}
        self.assertEqual(DIRECT["door_lock"]["required"], [])
        self.assertNotIn("required", wire["door_lock"])
        self.assertEqual(wire["door_lock"]["additionalProperties"], False)
        for tool in LEGACY:
            name = tool["name"]
            if name in wire:
                self.assertIn("description", tool["parameters"]["properties"]["intent"])
                self.assertNotIn("description", wire[name]["properties"]["intent"])
                self.assertEqual(wire[name]["required"], ["intent"])
