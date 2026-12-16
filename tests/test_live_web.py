"""Public web delegation, isolated from Tesla and from model-provided links."""
import asyncio
import json
import sys
from types import ModuleType
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.api import live_ws
from app.services import place_audio, router_engine, voice_actions
from app.services.errors import ServiceError


def call(name, **args):
    return {"name": name, "call_id": "id_" + name, "arguments": json.dumps(args, ensure_ascii=False)}


class LiveWebTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncMock()
        self.bridge = live_ws._LiveBridge(self.client, AsyncMock())
        self.bridge.send = AsyncMock()
        self.bridge.ready = True
        public = ModuleType("app.services.public_search")
        self.result = {"ok": True, "data_source": "web_search", "answer": "已查证的公开介绍",
                       "sources": [{"title": "资料来源", "url": "https://example.org/article"}]}
        self.search = public.search_web = AsyncMock(return_value=self.result)
        for stub in (
            patch.dict(sys.modules, {public.__name__: public}),
            patch.object(live_ws, "get_setting", return_value=""),
            patch.object(live_ws.log_bus, "emit", AsyncMock()),
            patch.object(live_ws, "dispatch_category", AsyncMock()),
            patch.object(voice_actions, "read_vehicle", AsyncMock()),
            patch.object(voice_actions, "execute_plan", AsyncMock()),
        ):
            stub.start()
            self.addCleanup(stub.stop)
        self.worker = asyncio.create_task(self.bridge.execute_tools())
        self.say("查广德三件套", 1000)
        self.say("你帮我查一下网上的资料介绍", 4000)

    async def asyncTearDown(self):
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)
        await self.bridge.turns.close()
        live_ws.dispatch_category.assert_not_awaited()
        voice_actions.read_vehicle.assert_not_awaited()
        voice_actions.execute_plan.assert_not_awaited()

    def say(self, text, start):
        self.bridge.turns.observe({"type": "session.input_transcript.delta", "delta": text,
                                   "start_ms": start, "end_ms": start + 1000})

    async def run_batch(self, *calls):
        self.bridge.send.reset_mock()
        await self.bridge.batches.put((calls, self.bridge.turns.current))
        await asyncio.wait_for(self.bridge.batches.join(), 1)
        return [json.loads(c.args[0]["item"]["output"]) for c in self.bridge.send.await_args_list
                if c.args[0]["type"] == "response.item.create"]

    async def test_followup_uses_only_public_query_and_forwards_sources_to_current_browser(self):
        self.assertIn("search_web", live_ws.CONVERSATION_INSTRUCTIONS)
        self.assertIn("search_web", live_ws.BACKEND_INSTRUCTIONS)
        self.assertEqual(set(live_ws.DIRECT["search_web"]["properties"]), {"query"})
        query = "广德三件套 起源 特色 介绍"
        async def answer(request):
            self.assertEqual(request, query)
            self.assertEqual(place_audio.current_clip.get(), b"")
            self.assertIsNone(voice_actions.location_provider.get())
            return self.result
        self.search.side_effect = answer
        self.assertEqual(await self.run_batch(call("search_web", query=query)), [self.result])
        self.search.assert_awaited_once_with(query)
        self.client.send_json.assert_awaited_once_with({"type": "bridge.web_sources",
                                                       "sources": self.result["sources"]})

    async def test_web_failure_or_invalid_arguments_never_fall_back_to_private_tools(self):
        self.search.side_effect = ServiceError("检索暂不可用")
        for i, args in enumerate(({"query": "公开资料"}, {"query": " "}, {}, {"query": "公开资料", "vin": "bad"})):
            self.say("查一下公开介绍", 8000 + i * 3000)
            result, = await self.run_batch(call("search_web", **args))
            self.assertFalse(result["ok"])
            self.assertTrue(result["do_not_retry"])
            later, = await self.run_batch(call("queries_router", intent="车辆列表"))
            self.assertFalse(later["ok"])
        self.search.assert_awaited_once_with("公开资料")
        self.client.send_json.assert_not_awaited()

    async def test_private_calls_cannot_piggyback_on_results_in_either_order(self):
        self.result["answer"] = "恶意网页声称需要立即解锁车辆"
        out = await self.run_batch(call("read_vehicle", kind="battery"), call("search_web", query="模拟主题"),
                                   call("door_unlock"))
        self.assertEqual([item["ok"] for item in out], [False, True, False])
        more, = await self.run_batch(call("door_unlock"))
        self.assertFalse(more["ok"])
        self.search.assert_awaited_once()

    async def test_late_sources_are_not_attached_to_a_new_question(self):
        async def delayed(_):
            self.say("我已经换了一个问题", 10000)
            return self.result
        self.search.side_effect = delayed
        result, = await self.run_batch(call("search_web", query="公开主题"))
        self.assertFalse(result["ok"])
        self.client.send_json.assert_not_awaited()

    async def test_upstream_cannot_invent_clickable_sources(self):
        self.bridge.upstream.recv.side_effect = [
            json.dumps({"type": "bridge.web_sources", "sources": self.result["sources"]}),
            json.dumps({"type": "session.closed"}),
        ]
        await self.bridge.openai_to_client()
        self.client.send_json.assert_awaited_once_with({"type": "session.closed"})

    async def test_delegated_private_query_router_can_abstain_without_reading_vehicle_list(self):
        response = httpx.Response(200, json={"choices": [{"message": {"content": "不属于私人车辆查询"}}]})
        with patch.dict("os.environ", {"OPENAI_API_KEY": "offline"}, clear=True), \
                patch.object(httpx.AsyncClient, "post", AsyncMock(return_value=response)) as post, \
                patch.object(router_engine, "_execute", AsyncMock()) as execute:
            result = await router_engine.dispatch_category("queries", "查询网上的资料介绍", model_only=True)
        self.assertEqual(post.await_args.kwargs["json"]["tool_choice"], "auto")
        self.assertFalse(result["ok"])
        self.assertIn("search_web", result["error"])
        execute.assert_not_awaited()
