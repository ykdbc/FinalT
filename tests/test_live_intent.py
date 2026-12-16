"""Model-selected Live actions with all external boundaries stubbed."""
import time
import unittest
from unittest.mock import AsyncMock, patch

from app.services import voice_actions
from app.services.errors import ServiceError
from app.services.live_turns import LiveTurns, Turn


class LiveIntentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = LiveTurns(AsyncMock(), "intent")
        self.execute = AsyncMock(return_value={"ok": True})
        self.read = AsyncMock(return_value={"ok": True})
        for name, mock in (("execute_plan", self.execute), ("read_vehicle", self.read)):
            stub = patch.object(voice_actions, name, mock)
            stub.start()
            self.addCleanup(stub.stop)

    async def route(self, words, tool, **args):
        self.session.current = Turn(1, text=words, updated=time.monotonic())
        return await self.session.route(AsyncMock(), "intent", tool, "", self.session.current, tool_args=args)

    async def test_model_temperature_preserves_explicit_power_veto_and_final_value(self):
        for words in ("不要开空调，只把温度调到23度", "空调之前是21度，帮我调到23度",
                      "我现在想要车内温度23度", "温度设到二十三度，不用打开空调"):
            with self.subTest(words=words):
                await self.route(words, "set_cabin_temperature", driver_temp=23, passenger_temp=23)
                self.assertEqual(self.execute.await_args.args[2],
                                 [("set_temps", {"driver_temp": 23, "passenger_temp": 23})])
        self.assertEqual(self.execute.await_count, 4)
        self.read.assert_not_called()

    async def test_out_of_range_model_temperature_rejected_and_multi_task_allowed(self):
        for target in (14, 29, 23.3):
            with self.subTest(target=target), self.assertRaises(ServiceError):
                await self.route("把空调温度调到目标值", "set_cabin_temperature", driver_temp=target, passenger_temp=target)
        self.execute.assert_not_called()
        # AI-structured temperature works even alongside seat heating or queries in the same sentence.
        await self.route("查一下电量，顺便把空调设到25度，主驾驶座椅加热打开1档", "set_cabin_temperature",
                         driver_temp=25, passenger_temp=25)
        self.assertEqual(self.execute.await_args.args[2],
                         [("set_temps", {"driver_temp": 25.0, "passenger_temp": 25.0})])

    async def test_media_requests_and_direction(self):
        for words, command in (("音量加大一点", "media_volume_up"), ("音量减小一点", "media_volume_down"),
                               ("音乐小声点", "media_volume_down"), ("能不能帮我切到下一首", "media_next_track")):
            with self.subTest(words=words):
                await self.route(words, command)
                self.assertEqual(self.execute.await_args.args[2], [(command, {})])
        await self.route("把音量调到五", "adjust_volume", volume=5)
        self.assertEqual(self.execute.await_count, 5)

    async def test_media_volume_bounds_and_multi_task_sentence(self):
        for bad_vol in (-1, 12):
            with self.subTest(bad_vol=bad_vol), self.assertRaises(ServiceError):
                await self.route("把音量调一下", "adjust_volume", volume=bad_vol)
        self.execute.assert_not_called()
        # Volume works even when another number (25°C) appears later in the same sentence.
        await self.route("把音量调到5，空调温度调到25度", "adjust_volume", volume=5)
        self.assertEqual(self.execute.await_args.args[2], [("adjust_volume", {"volume": 5})])

    async def test_navigation_context_is_not_a_veto_on_vehicle_queries(self):
        for words in ("不用导航，查一下现在还剩多少电", "导航途中现在还剩多少电"):
            await self.route(words, "read_vehicle", kind="battery")
        await self.route("导航刚开始，前面那个数字再查一次", "read_vehicle", kind="battery")
        self.assertEqual(self.read.await_count, 3)
        self.execute.assert_not_called()

    async def test_temperature_question_never_receives_only_the_ac_power_state(self):
        self.read.return_value = {"ok": True, "executed": [{"result": {
            "data_source": "live", "climate_state": {"is_climate_on": True, "inside_temp": 21,
                                                       "driver_temp_setting": 23, "passenger_temp_setting": 23}}}]}
        words = "空调现在多少度"
        self.session.observe({"type": "session.input_transcript.delta", "delta": words})
        turn = self.session.current
        await turn.lookup
        self.session.send.assert_not_called()
        result = await self.session.route(AsyncMock(), "intent", "read_vehicle", "", turn,
                                          tool_args={"kind": "climate"})
        self.assertEqual(result, self.read.return_value)
        self.read.assert_awaited_once()
