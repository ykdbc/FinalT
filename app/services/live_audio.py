"""Opt-in IMA ADPCM for the browser leg only. Live still uses mono PCM16 at 24 kHz."""

from __future__ import annotations

import base64
from bisect import bisect_left
import binascii
from collections.abc import Mapping
import struct
import sys

try:
    from audioop import lin2adpcm
except ImportError:  # Removed in Python 3.13. Keep the JSON PCM transport available.
    lin2adpcm = None

# Version, initial step index, first nonzero sample, total samples, leading
# zeros, trailing zeros. Each WebSocket message starts a new decoder state.
_HEADER = struct.Struct("<BBhHHH")
_STEPS = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41,
    45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190,
    209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
    876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499,
    2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845,
    8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350,
    22385, 24623, 27086, 29794, 32767,
)


def negotiate(params):
    # audioop consumes native-endian samples. The provider sends little-endian PCM.
    return (lin2adpcm is not None and sys.byteorder == "little"
            and isinstance(params, Mapping) and params.get("audio") == "ima1")


def encode_ima1(delta: str) -> bytes | None:
    """Return a complete binary frame or None to pass through the original event."""
    if not isinstance(delta, str) or not delta or lin2adpcm is None:
        return None
    try:
        pcm = base64.b64decode(delta, validate=True)
    except (ValueError, binascii.Error):
        return None
    count, odd = divmod(len(pcm), 2)
    if odd or not 0 < count <= 65535:
        return None

    # Only whole zero samples are padding. A nonzero int16 can have one zero byte.
    head = (len(pcm) - len(pcm.lstrip(b"\0"))) // 2
    if head == count:
        return _HEADER.pack(1, 0, 0, count, count, 0)
    tail = (len(pcm) - len(pcm.rstrip(b"\0"))) // 2
    body = pcm[2 * head:2 * (count - tail)]
    if b"\0" * 32 in body:
        # Preserve embedded digital pauses exactly, without splitting a delta.
        return None

    # Start at the local waveform slope, not minimum gain. Starting at step
    # seven for every block can audibly clip the onset of a loud syllable.
    samples = memoryview(body).cast("h")
    slope = max((abs(samples[i] - samples[i-1]) for i in range(1, min(len(samples), 9))), default=0)
    index = min(88, bisect_left(_STEPS, slope))
    header = _HEADER.pack(1, index, samples[0], count, head, tail)
    # audioop writes the high nibble first and discards any unpaired nibble.
    # Pad to a pair. The decoder stops at the sample count in the header.
    data = body[2:] + (b"\0\0" if len(samples) % 2 == 0 else b"")
    encoded, _ = lin2adpcm(data, 2, (samples[0], index))
    return header + encoded
