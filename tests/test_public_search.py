"""Network-free checks at the Responses boundary."""
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from app.services import public_search as web
from app.services.errors import ServiceError


def response(*notes):
    return {"status":"completed","output":[
        {"type":"web_search_call","status":"completed","action":{"sources":[]}},
        {"type":"message","content":[{"type":"output_text","text":"检索结果","annotations":list(notes)}]}]}


class PublicSearch(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"OPENAI_API_KEY":"fixture","TESLA_VIN":"private",
                           "OPENAI_BASE_URL":"https://api.openai.com/v1"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        client = patch.object(web.httpx,"AsyncClient")
        self.post = client.start().return_value.__aenter__.return_value.post
        self.addCleanup(client.stop)
        events = patch.object(web.log_bus,"emit",AsyncMock())
        self.log = events.start()
        self.addCleanup(events.stop)

    async def test_only_public_subject_and_real_sources(self):
        source = {"type":"url_citation","title":"资料","url":"https://example.org/a"}
        self.post.return_value = httpx.Response(200,json=response(source,source,
            {"type":"url_citation","url":"javascript:bad()"}))
        data = await web.search_web("查一下大熊猫寿命")
        self.assertEqual(data["sources"],[{"title":"资料","url":"https://example.org/a"}])
        self.assertEqual(data["answer"], "检索结果")
        payload = self.post.await_args.kwargs["json"]
        self.assertEqual(payload["input"],"查一下大熊猫寿命")
        self.assertNotIn("private",str(payload))
        self.assertNotIn("大熊猫",str(self.log.await_args_list))
        self.assertFalse(payload["store"])
        self.assertEqual(payload["tool_choice"],"required")
        self.assertEqual([tool["type"] for tool in payload["tools"]],["web_search"])
        self.assertTrue(payload["tools"][0]["external_web_access"])

    async def test_answer_without_real_lookup_or_citation_is_not_web_evidence(self):
        no_search = response({"type":"url_citation","url":"https://example.org"})
        no_search["output"].pop(0)
        for body in (no_search, response(),dict(status="failed"),response({"type":"url_citation","url":"file:///x"})):
            self.post.return_value = httpx.Response(200,json=body)
            with self.assertRaises(ServiceError):
                await web.search_web("近期有什么天文现象")

    async def test_location_credentials_and_identifiers_stay_out_of_search(self):
        for q in ("邮箱 test@example.net","车辆 L1234567890123456","30.55128,119.15234","Bearer dontsend"):
            with self.assertRaises(ServiceError):
                await web.search_web(q)
        self.post.assert_not_called()

    async def test_no_http_body_or_credentials_in_errors(self):
        for r in (httpx.Response(403,text="private message"),httpx.Response(200,text="private message")):
            self.post.return_value=r
            with self.assertRaises(ServiceError) as ex:
                await web.search_web("近期节日")
            self.assertNotIn("private",str(ex.exception))
        self.post.side_effect = httpx.ReadTimeout("private-url")
        with self.assertRaises(ServiceError) as ex:
            await web.search_web("互联网的历史")
        self.assertNotIn("private",str(ex.exception))
