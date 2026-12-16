import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.services import baidu_map, tesla, user_memory
from app.services.live_turns import LiveTurns


class StoreTermNormalizationTests(unittest.TestCase):
    def test_search_terms_normalize_apple_store_branch_and_preserve_hotel(self):
        terms = baidu_map._search_terms("Apple Store西湖店", "杭州")
        self.assertIn("Apple Store西湖店", terms)
        self.assertIn("Apple 西湖", terms)
        terms2 = baidu_map._search_terms("杭州Apple Store西湖店", "杭州")
        self.assertIn("Apple 西湖", terms2)
        hotel = baidu_map._search_terms("西湖大酒店", "杭州")
        self.assertEqual(hotel, ["西湖大酒店"])


class UserMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.mem_file = str(Path(self.tmp.name) / "user_memory.json")
        self.env = patch.dict(os.environ, {"USER_MEMORY_PATH": self.mem_file})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_remember_prompt_notes_and_forget(self):
        self.assertEqual(user_memory.prompt_notes(), "")
        res1 = user_memory.remember("place", "家", "杭州西湖区文三路100号")
        res2 = user_memory.remember("habit", "空调", "默认22度，主驾加热1档")
        self.assertTrue(res1["ok"])
        self.assertTrue(res2["ok"])
        notes = user_memory.prompt_notes()
        self.assertIn("杭州西湖区文三路100号", notes)
        self.assertIn("默认22度", notes)

        removed = user_memory.forget("place", "家")
        self.assertTrue(removed["removed"])
        self.assertNotIn("杭州西湖区文三路100号", user_memory.prompt_notes())
        self.assertIn("默认22度", user_memory.prompt_notes())


class WakeNotifierAndMemoryToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_wake_and_wait_notifies_and_records_stats(self):
        tesla._wake_online_until = 0.0
        tesla._wake_task = None
        notified = []

        async def on_wake():
            notified.append("waking")

        stats = {"ms": 0, "count": 0}
        t_notify = tesla.wake_notifier.set(on_wake)
        t_stats = tesla.wake_stats.set(stats)
        try:
            with patch.object(tesla, "_do_wake_and_wait", AsyncMock(return_value=True)):
                ok = await tesla.wake_and_wait()
            self.assertTrue(ok)
            self.assertEqual(notified, ["waking"])
            self.assertEqual(stats["count"], 1)
            self.assertGreaterEqual(stats["ms"], 0)

            # Cached online skips wake_notifier
            tesla._wake_online_until = time.monotonic() + 10.0
            ok2 = await tesla.wake_and_wait()
            self.assertTrue(ok2)
            self.assertEqual(notified, ["waking"])
            self.assertEqual(stats["count"], 1)
        finally:
            tesla.wake_notifier.reset(t_notify)
            tesla.wake_stats.reset(t_stats)
            tesla._wake_online_until = 0.0

    async def test_live_turns_routes_remember_and_forget_preference(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem_file = str(Path(tmp) / "user_memory.json")
            with patch.dict(os.environ, {"USER_MEMORY_PATH": mem_file}):
                turns = LiveTurns(AsyncMock(), "sess12345678")
                turns.observe({"type": "session.input_transcript.delta", "delta": "记住公司地址是滨江网易大厦"})
                res = await turns.route(
                    AsyncMock(), "ctx", "remember_preference", "", turns.current,
                    tool_args={"category": "place", "key": "公司", "value": "滨江网易大厦"},
                )
                self.assertTrue(res["ok"])
                self.assertEqual(user_memory.load()["places"]["公司"], "滨江网易大厦")

                turns.observe({"type": "session.input_transcript.delta", "delta": "忘掉公司地址", "start_ms": 5000, "end_ms": 6000})
                res2 = await turns.route(
                    AsyncMock(), "ctx", "forget_preference", "", turns.current,
                    tool_args={"category": "place", "key": "公司"},
                )
                self.assertTrue(res2["ok"])
                self.assertTrue(res2["removed"])
                self.assertEqual(user_memory.load()["places"], {})


if __name__ == "__main__":
    unittest.main()
