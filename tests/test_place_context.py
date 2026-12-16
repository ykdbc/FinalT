"""Exercise spoken place fields across the actual Live tool/session boundary."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services import local_places, navigation_session as nav, place_context as context, tesla, trip_planner
from app.services.live_turns import LiveTurns


def fields(place="藏吴村", town="鄣吴镇", region="安吉县", initials="swc"):
    return dict(name=place, town=town, region=region, initials=initials)


def hits(*names, confirmed=True):
    return dict(ok=True, region="安吉县", coordinate_system="gcj02ll", locality_confirmed=confirmed,
                locality_evidence="spoken_initials" if confirmed else "similar",
                pois=[dict(name=name, address="安吉县鄣吴镇", lat=30.5, lon=119.6) for name in names])


class PlaceContextTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = LiveTurns(AsyncMock(), "test-spelling")
        self.addCleanup(nav._sessions.pop, "test-spelling", None)
        self.send = AsyncMock(side_effect=AssertionError("unexpected vehicle command"))
        for mock in (patch.object(tesla, "start_navigation", self.send),
                     patch.object(nav.log_bus, "emit", AsyncMock())):
            mock.start()
            self.addCleanup(mock.stop)

    def say(self, *texts):
        for idx, text in enumerate(texts):
            self.session.observe(dict(type="session.input_transcript.delta", delta=text,
                                      start_ms=idx*5000, end_ms=idx*5000+1900))

    async def call(self, **arguments):
        return await self.session.route(AsyncMock(), "test-spelling", "navigate_place", "",
                                        self.session.current, tool_args=arguments)

    async def test_scope_from_earlier_user_turns_and_missing_spelling_field(self):
        self.say("我说的是安吉县。", "鄣吴镇。", "查一下藏吴村，首字母 S W C。")
        with patch.object(context, "_extract", AsyncMock(return_value=fields())) as extract, \
             patch.object(nav, "_origin", AsyncMock(side_effect=AssertionError())) as origin, \
             patch.object(local_places, "search", AsyncMock(return_value=hits("上吴村"))) as search:
            result = await self.call(mode="search", query="藏吴村")
        self.assertEqual(extract.await_args.args[0], ("我说的是安吉县。", "鄣吴镇。"))
        origin.assert_not_awaited()
        self.assertEqual(search.await_args.args[0], local_places.Locality("藏吴村", "鄣吴镇", "安吉县", "swc"))
        self.assertFalse(result["navigation_sent"])
        self.assertEqual(LiveTurns(AsyncMock(), "other").place_history, ())
        self.send.assert_not_awaited()

    async def test_single_turn_spelling_does_not_skip_a_spoken_county_and_town(self):
        self.say("导航去安吉县鄣吴镇藏吴村，首字母 S W C")
        with patch.object(context, "_extract", AsyncMock(return_value=fields(initials=""))), \
             patch.object(nav, "_origin", AsyncMock(side_effect=AssertionError())), \
             patch.object(local_places, "search", AsyncMock(return_value=hits("上吴村"))) as search:
            await self.call(mode="search", query="藏吴村", initials="SWC")
        self.assertEqual(search.await_args.args[0], local_places.Locality("藏吴村", "鄣吴镇", "安吉县", "swc"))
        self.send.assert_not_awaited()

    async def test_unavailable_context_shows_current_county_without_auto_sending(self):
        self.say("在德清县查一下。", "我说的是藏吴村，首字母 S W C。")
        rows = [dict(name=name, city="湖州市", district="安吉县", town="鄣吴镇",
                     location=dict(lat=30.5, lng=119.6)) for name in ("上吴村", "藏吴村")]
        with patch.object(context, "_extract", AsyncMock(return_value=None)), \
             patch.object(nav, "_origin", AsyncMock(return_value=(30.5, 119.6, "vehicle_realtime", {}))), \
             patch.object(local_places, "_area", AsyncMock(return_value=("安吉县", "湖州市"))), \
             patch.object(local_places, "_find", AsyncMock(return_value=rows)), \
             patch.object(trip_planner, "_choose", AsyncMock(side_effect=AssertionError())) as judge:
            result = await self.call(mode="navigate", query="藏吴村", initials="SWC")
        self.assertFalse(result["requires_selection"])
        self.assertFalse(result["navigation_sent"])
        poi, = result["executed"][0]["result"]["pois"]
        self.assertIn("安吉县鄣吴镇", poi["address"])
        self.assertEqual(poi["name"], "上吴村")
        judge.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_latest_scope_wins_and_restarts_search(self):
        self.say("先在德清县找一下。", "改到安吉县，查上吴村。")
        with patch.object(context, "_extract", AsyncMock(return_value=fields("上吴村", "", "安吉县", ""))), \
             patch.object(local_places, "search", AsyncMock(return_value=hits("上吴村"))) as search:
            await self.call(mode="search", query="上吴村", region="德清县")
        self.assertEqual(search.await_args.args[0].region, "安吉县")
        self.send.assert_not_awaited()

    async def test_constrained_schema_cannot_substitute_asr_initials(self):
        response = httpx.Response(200, request=httpx.Request("POST", "https://example.invalid"),
            json={"choices":[{"message":{"content":json.dumps(fields())}}]})
        with patch.dict("os.environ", {"OPENAI_API_KEY": "offline"}, clear=True), \
             patch.object(httpx.AsyncClient, "post", AsyncMock(return_value=response)) as post:
            for raw, expected in (("藏吴村，Ｓ、Ｗ、Ｃ", ["", "swc"]), ("藏吴村", [""])):
                await context._extract((), raw, "")
                schema = post.await_args.kwargs["json"]["response_format"]["json_schema"]["schema"]
                self.assertEqual(schema["properties"]["initials"]["enum"], expected)

    async def test_generated_abbreviation_must_not_filter_out_the_real_place(self):
        with patch.object(context, "_extract", AsyncMock(return_value=fields("藏吴村", "", "", "zwc"))):
            place = await context.resolve(local_places.parse("藏吴村", initials="ZWC"), "去藏吴村")
        self.assertEqual(place.initials, "")

    async def test_new_spelling_cannot_reuse_previous_result(self):
        self.say("帮我查藏吴村")
        with patch.object(context, "_extract", AsyncMock(side_effect=[
                fields("藏吴村", "", "", ""), fields("藏吴村", "", "", "swc")])), \
             patch.object(nav, "_origin", AsyncMock(return_value=(30.5, 119.6, "vehicle_realtime", {}))), \
             patch.object(local_places, "search", AsyncMock(side_effect=[hits("藏吴村"), hits("上吴村")])) as search, \
             patch.object(trip_planner, "_choose", AsyncMock(side_effect=trip_planner.NoReliableMatch("未确定"))):
            await self.call(mode="search", query="藏吴村")
            self.session.observe(dict(type="session.input_transcript.delta", delta="首字母是 S W C，规划路线",
                                      start_ms=7200, end_ms=9200))
            result = await self.call(mode="navigate", query="藏吴村", initials="SWC")
        self.assertEqual(search.await_count, 2)
        self.assertEqual(search.await_args.args[0].initials, "swc")
        self.assertFalse(result["requires_selection"])
        self.assertFalse(result["navigation_sent"])
        self.send.assert_not_awaited()

    async def test_no_match_never_relaxes_spelling_or_sends(self):
        self.say("导航到藏吴村，S W C")
        with patch.object(nav, "_origin", AsyncMock(return_value=(30.5, 119.6, "vehicle_realtime", {}))), \
             patch.object(local_places, "search", AsyncMock(return_value=hits(confirmed=False))):
            result = await self.call(mode="navigate", query="藏吴村", initials="s w c")
        self.assertIn("SWC", result["error"])
        self.assertFalse(result["navigation_sent"])
        self.send.assert_not_awaited()
