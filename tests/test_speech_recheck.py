"""Tests for general speech re-listening via official gpt-transcribe."""
from __future__ import annotations

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from app.api import live_ws
from app.services import place_audio


def pcm(ms, sample=100):
    return sample.to_bytes(2, "little", signed=True) * (24 * ms)


class SpeechRecheckTests(unittest.IsolatedAsyncioTestCase):
    async def test_recheck_speech_uses_official_endpoint_only(self):
        seen = []

        def handler(request):
            seen.append((str(request.url), request.headers.get("authorization"), request.content))
            return httpx.Response(200, json={"text": "跟我聊一下波粒二象性。"})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient
        with patch.object(place_audio, "get_setting", side_effect=lambda k, d="": {"OPENAI_API_KEY": "sk-test"}.get(k, d)), \
                patch.object(httpx, "AsyncClient", side_effect=lambda **kw: real_client(transport=transport, **kw)):
            text = await place_audio.recheck_speech(pcm(400))
        self.assertEqual(text, "跟我聊一下波粒二象性。")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "https://api.openai.com/v1/audio/transcriptions")
        self.assertIn(b"gpt-transcribe", seen[0][2])

        # Non-official base URL must never receive audio.
        with patch.object(place_audio, "get_setting",
                          side_effect=lambda k, d="": {"OPENAI_API_KEY": "sk-test", "OPENAI_BASE_URL": "https://proxy.example/v1"}.get(k, d)):
            self.assertEqual(await place_audio.recheck_speech(pcm(400)), "")
        self.assertEqual(await place_audio.recheck_speech(b""), "")
        self.assertEqual(await place_audio.recheck_speech(b"\x01\x00\x02"), "")

    async def test_unclear_live_reply_triggers_single_recheck_and_commentary(self):
        upstream = AsyncMock()
        client = AsyncMock(query_params={})
        bridge = live_ws._LiveBridge(client, upstream)
        bridge.ready = True
        bridge.trace = Mock()
        bridge.place_audio.append(pcm(3000))
        bridge.turns.observe({"type": "session.input_transcript.delta", "delta": "跟我聊一下《玻璃二上信》。", "start_ms": 1000, "end_ms": 2200})

        with patch.object(place_audio, "recheck_speech", AsyncMock(return_value="跟我聊一下波粒二象性。")) as recheck:
            bridge.turns.observe({"type": "session.output_transcript.delta", "delta": "因为“玻璃二上信”这几个字我有点不太确定。"})
            bridge._maybe_recheck_unclear(bridge.turns.current)
            bridge._maybe_recheck_unclear(bridge.turns.current)
            await asyncio.gather(*list(bridge.recheck_tasks))
        recheck.assert_awaited_once()
        upstream.send.assert_awaited_once()
        payload = json.loads(upstream.send.call_args.args[0])
        self.assertEqual(payload["type"], "session.commentary.append")
        self.assertIn("波粒二象性", payload["content"])
        self.assertIn("不要自动执行车辆控制", payload["content"])
        bridge.trace.event.assert_called_once_with("speech_recheck", 1, changed=True)

    async def test_clear_reply_never_triggers_recheck(self):
        upstream = AsyncMock()
        client = AsyncMock(query_params={})
        bridge = live_ws._LiveBridge(client, upstream)
        bridge.ready = True
        bridge.place_audio.append(pcm(3000))
        bridge.turns.observe({"type": "session.input_transcript.delta", "delta": "你好", "start_ms": 1000, "end_ms": 1500})
        with patch.object(place_audio, "recheck_speech", AsyncMock(return_value="你好")) as recheck:
            bridge.turns.observe({"type": "session.output_transcript.delta", "delta": "你好呀，有什么可以帮你的？"})
            bridge._maybe_recheck_unclear(bridge.turns.current)
            await asyncio.gather(*list(bridge.recheck_tasks))
        recheck.assert_not_awaited()
        upstream.send.assert_not_awaited()
