"""Offline browser audio transport checks, including the unchanged JSON path."""

import base64
import json
import math
import struct
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.api import live_ws
from app.services import live_audio


def pcm(samples):
    return base64.b64encode(struct.pack(f"<{len(samples)}h", *samples)).decode("ascii")


def decode(packet):
    from audioop import adpcm2lin

    version, index, first, count, head, tail = struct.unpack_from("<BBhHHH", packet)
    body = count - head - tail
    assert version == 1 and 0 <= index <= 88 and body >= 0
    assert len(packet) == 10 + body // 2
    raw, _ = adpcm2lin(packet[10:], 2, (first, index))
    values = (struct.pack("<h", first) + raw)[:body * 2]
    return list(struct.unpack(f"<{count}h", bytes(head * 2) + values + bytes(tail * 2)))


has_codec = live_audio.negotiate({"audio": "ima1"})


@unittest.skipUnless(has_codec, "No native little-endian IMA encoder")
class AudioCodecTests(unittest.TestCase):
    def test_preserve_duration_padding_and_last_half_byte(self):
        for length in (1, 2, 3, 4, 2399, 2400):
            with self.subTest(length=length):
                # Both edge samples can have one zero byte. Neither is silence.
                samples = [0] * 17 + [256] * length + [0] * 19
                self.assertEqual(decode(live_audio.encode_ima1(pcm(samples))), samples)
        silence = live_audio.encode_ima1(pcm([0] * 2400))
        self.assertEqual(len(silence), 10)
        self.assertEqual(decode(silence), [0] * 2400)
        # Unpaired final code must survive even if it is not zero.
        pair = live_audio.encode_ima1(pcm([1, 15000]))
        self.assertGreater(decode(pair)[1], 12000)

    def test_embedded_pause_and_malformed_frames_fall_back_to_pcm(self):
        for delta in (None, "", "?", "AA==", pcm([0] * 65536), pcm([123] + [0] * 24 + [1000])):
            self.assertIsNone(live_audio.encode_ima1(delta))

    def test_independent_frames_keep_onsets_and_voiced_waveform(self):
        # Independent blocks avoid prediction drift after JSON or silence.
        samples = [round(10000 * math.sin(2 * math.pi * 550 * i / 24000) +
                         3000 * math.cos(2 * math.pi * 2200 * i / 24000)) for i in range(2400)]
        packet = live_audio.encode_ima1(pcm(samples))
        self.assertEqual(len(packet), 1210)
        restored = decode(packet)
        self.assertEqual(restored[0], samples[0])
        self.assertLess(max(abs(a - b) for a, b in zip(samples[:8], restored)), 600)
        signal = sum(x * x for x in samples)
        noise = sum((a - b) ** 2 for a, b in zip(samples, restored))
        self.assertGreater(10 * math.log10(signal / noise), 30)
        live_audio.encode_ima1(pcm([32767, -32768, 1]))
        self.assertEqual(packet, live_audio.encode_ima1(pcm(samples)))


class BridgeTransportTests(unittest.IsolatedAsyncioTestCase):
    async def relay(self, params):
        seen = []
        client = AsyncMock(query_params=params)
        client.send_json.side_effect = seen.append
        client.send_bytes.side_effect = seen.append
        audio = {"type": "session.output_audio.delta", "delta": pcm([0] * 2400)}
        text = {"type": "session.output_transcript.delta", "delta": "你好", "start_ms": 20}
        mixed = {"type": "session.output_audio.delta", "delta": pcm([10] + [0] * 24 + [123])}
        events = [{"type": "session.started"}, audio, text, mixed, audio, {"type": "session.closed"}]
        upstream = AsyncMock()
        upstream.recv.side_effect = [json.dumps(event) for event in events]
        bridge = live_ws._LiveBridge(client, upstream)
        bridge.usage, bridge.trace, bridge.memory = Mock(), Mock(), Mock()
        await bridge.openai_to_client()
        self.assertTrue(bridge.closed.is_set())
        self.assertEqual([call.args[0] for call in bridge.memory.observe.call_args_list], events)
        bridge.trace.observe.assert_called_once_with(text, 0)
        bridge.usage.audio.assert_called_once_with(events[-1])
        self.assertEqual(seen[0], events[0])
        self.assertEqual(seen[3:5], [text, mixed])
        self.assertEqual(seen[-1], events[-1])
        self.assertEqual(len(seen), len(events) + 1)
        bridge.client_metadata({"type": "session.client_timing", "queue_ms": 83, "jitter_reserve_ms": 320,
                                "ima_packets": 999, "audio_payload_bytes": 1, "pcm_packets": 17})
        stats = bridge.trace.event.call_args.kwargs
        self.assertEqual(stats["jitter_reserve_ms"], 320)
        self.assertEqual(stats["ima_packets"], sum(isinstance(v, bytes) for v in seen))
        self.assertEqual(stats["pcm_packets"], 3 - stats["ima_packets"])
        self.assertEqual(stats["audio_payload_bytes"], sum(len(v) if isinstance(v, bytes) else len(v["delta"])
                                                          for v in (seen[2], seen[4], seen[5])))
        return seen

    async def test_no_binary_for_old_clients_unknown_modes_or_missing_encoder(self):
        for params in ({}, {"audio": "unknown"}, None):
            seen = await self.relay(params)
            self.assertEqual(seen[1], {"type": "bridge.ready", "client_timing": True})
            self.assertEqual(seen[2]["delta"], pcm([0] * 2400))
        with patch.object(live_audio, "lin2adpcm", None):
            seen = await self.relay({"audio": "ima1"})
            self.assertNotIn("audio", seen[1])
            self.assertTrue(all(isinstance(event, dict) for event in seen))

    @unittest.skipUnless(has_codec, "No native little-endian IMA encoder")
    async def test_negotiation_preserves_order_control_events_and_json_fallback(self):
        seen = await self.relay({"audio": "ima1"})
        self.assertEqual(seen[1], {"type": "bridge.ready", "client_timing": True, "audio": "ima1"})
        self.assertEqual(decode(seen[2]), [0] * 2400)
        self.assertEqual(seen[2], seen[5])
