from __future__ import annotations

import asyncio
from email import policy
from email.parser import BytesParser
import io
import os
import unittest
from unittest.mock import patch
import wave

import httpx

from app.services import place_audio as audio


def pcm(ms, sample=1):
    return sample.to_bytes(2, "little", signed=True) * (24 * ms)


class PlaceAudioTests(unittest.TestCase):
    def test_sample_clock_and_limited_padding(self):
        ring = audio.PlaceAudio()
        ring.append(pcm(500, 1))
        ring.append(pcm(600, 2))
        ring.append(pcm(700, 3))
        self.assertEqual(ring.clip(500, 1100), pcm(150, 1) + pcm(600, 2) + pcm(150, 3))
        self.assertEqual(ring.clip(0, 50), pcm(200, 1))
        self.assertEqual(ring.clip(1700, 1800), pcm(250, 3))

    def test_rolling_window_checks_absolute_bounds_including_oversized_packets(self):
        ring = audio.PlaceAudio()
        ring.append(pcm(20_000))
        ring.append(pcm(500, 2))
        self.assertEqual(ring.clip(4500, 20500), pcm(15500) + pcm(500, 2))
        self.assertEqual(ring.clip(4499, 20500), b"")
        self.assertEqual(ring.clip(4499, 4600), b"")
        self.assertEqual(ring.clip(20400, 20501), b"")
        self.assertEqual(ring.clip(0, 2000), b"")
        self.assertEqual(ring.clip(19850, 20200), pcm(300) + pcm(350, 2))

    def test_invalid_timestamps_never_fall_back_to_recent_audio(self):
        ring = audio.PlaceAudio()
        ring.append(pcm(500))
        for start, end in ((None, 100), (0, None), (100, 50), (-10, 150),
                           (100, 100), (True, 120), (0, 0.5), ("0", "500")):
            with self.subTest(start=start, end=end):
                self.assertEqual(ring.clip(start, end), b"")
        ring.append(b"x")
        self.assertEqual(ring.clip(100, 200), b"")


def multipart(request):
    header = "Content-Type: " + request.headers["Content-Type"] + "\r\n\r\n"
    parts = BytesParser(policy=policy.default).parsebytes(header.encode() + request.content)
    result = {}
    for part in parts.iter_parts():
        name = part.get_param("name", header="content-disposition")
        result.setdefault(name, []).append(part.get_payload(decode=True))
    return result


class RecheckTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        key = patch.dict(os.environ, {"OPENAI_API_KEY": "mock-key"}, clear=True)
        key.start()
        self.addCleanup(key.stop)
        self.token = audio.current_clip.set(pcm(600))
        self.requests = []
        self.reply = httpx.Response(200, json={"text": " 去上吴村。 ", "languages": [{"code": "zh"}]})
        real = httpx.AsyncClient

        async def respond(request):
            self.requests.append(request)
            return await self.reply(request) if callable(self.reply) else self.reply

        def client(**kwargs):
            self.assertFalse(kwargs["trust_env"])
            self.assertFalse(kwargs["follow_redirects"])
            return real(transport=httpx.MockTransport(respond), **kwargs)

        patcher = patch.object(audio.httpx, "AsyncClient", side_effect=client)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def asyncTearDown(self):
        audio.current_clip.reset(self.token)

    async def test_only_names_and_current_wav_sent_to_official_endpoint(self):
        os.environ["OPENAI_BASE_URL"] = "https://api.openai.com/v1/"
        text = await audio.recheck(["上吴村", "鄣吴村", "上吴村", "路12号", "30.10,119.7", "坏\n值", {"address": "任意地址"}])
        self.assertEqual(text, "去上吴村。")
        self.assertEqual(len(self.requests), 1)
        req = self.requests[0]
        self.assertEqual(str(req.url), "https://api.openai.com/v1/audio/transcriptions")
        self.assertEqual(req.headers["Authorization"], "Bearer mock-key")
        self.assertEqual(req.method, "POST")
        fields = multipart(req)
        self.assertEqual(fields["model"], [b"gpt-transcribe"])
        self.assertEqual(fields["languages[]"], [b"zh"])
        self.assertNotIn("language", fields)
        self.assertEqual(fields["keywords[]"], ["上吴村".encode(), "鄣吴村".encode()])
        with wave.open(io.BytesIO(fields["file"][0]), "rb") as f:
            self.assertEqual((f.getnchannels(), f.getsampwidth(), f.getframerate()), (1, 2, 24000))
            self.assertEqual(f.readframes(f.getnframes()), pcm(600))

    async def test_no_candidates_allows_plain_transcription(self):
        self.assertEqual(await audio.recheck([]), "去上吴村。")
        self.assertEqual(set(multipart(self.requests[0])), {"file", "model", "languages[]"})

    async def test_cannot_forward_to_another_endpoint_or_send_missing_audio(self):
        for base in ("http://api.openai.com/v1", "https://api.openai.com.attacker.invalid/v1",
                     "https://example.org/v1", "https://api.openai.com/v1?debug"):
            os.environ["OPENAI_BASE_URL"] = base
            self.assertEqual(await audio.recheck(["示例村"]), "")
        del os.environ["OPENAI_BASE_URL"]
        for clip in (b"", b"A", pcm(200, 0), pcm(16001)):
            audio.current_clip.set(clip)
            self.assertEqual(await audio.recheck(["示例村"]), "")
        audio.current_clip.set(pcm(400))
        del os.environ["OPENAI_API_KEY"]
        self.assertEqual(await audio.recheck([]), "")
        self.assertEqual(self.requests, [])

    async def test_no_redirect_retry_or_untrusted_error_passthrough(self):
        for reply in (httpx.Response(307, headers={"Location": "https://example.org/"}),
                      httpx.Response(429, text="private"), httpx.Response(200, text="private"),
                      httpx.Response(200, json={"text": ["not a transcript"]})):
            self.reply = reply
            self.requests.clear()
            self.assertEqual(await audio.recheck(["示例村"]), "")
            self.assertEqual(len(self.requests), 1)

    async def test_total_deadline_and_external_cancellation(self):
        entered = asyncio.Event()

        async def slow(request):
            entered.set()
            await asyncio.Event().wait()

        self.reply = slow
        with patch.object(audio, "_TIMEOUT", 0.05):
            self.assertEqual(await asyncio.wait_for(audio.recheck([]), 1), "")
        self.assertEqual(len(self.requests), 1)
        entered.clear()
        task = asyncio.create_task(audio.recheck([]))
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_two_simultaneous_clips_are_isolated(self):
        async def one(value):
            audio.current_clip.set(pcm(600, value))
            await asyncio.sleep(0)
            return await audio.recheck([])

        await asyncio.gather(one(2), one(3))
        received = []
        for req in self.requests:
            with wave.open(io.BytesIO(multipart(req)["file"][0]), "rb") as f:
                received.append(f.readframes(f.getnframes()))
        self.assertCountEqual(received, [pcm(600, 2), pcm(600, 3)])
        self.assertEqual(audio.current_clip.get(), pcm(600))
