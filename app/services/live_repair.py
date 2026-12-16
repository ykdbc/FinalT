"""An opt-in second transport for recent browser-bound Live audio only.

Both sockets run on the same event loop. The primary only writes to memory,
never waits for the repair client, and owns the entire lifetime of its ring.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from collections.abc import Mapping
from contextlib import suppress
import hashlib
import hmac
import json
import secrets

from app.core.security import COOKIE_NAME

_TTL = 4.8
_MAX_FRAMES = 50
_MAX_BYTES = 192 * 1024
_MAX_STREAMS = 128
_SEND_TIMEOUT = 2.0
_streams = {}


class _Ring:
    def __init__(self, cookie, active):
        self.key = secrets.token_urlsafe(16)
        self.owner = hashlib.sha256(cookie.encode()).digest()
        self.active = active
        self.frames = OrderedDict()
        self.size = self.seq = 0
        self.requests = deque()
        self.timer = self.worker = None
        self.closed = False

    def add(self, payload):
        seq = self.seq
        self.seq += 1  # One per main audio delta, including JSON fallback.
        if self.closed or not payload or not isinstance(payload, (bytes, str)):
            return
        if len(payload) > _MAX_BYTES or (isinstance(payload, str) and not payload.isascii()):
            return
        self.frames[seq] = (asyncio.get_running_loop().time() + _TTL, payload)
        self.size += len(payload)
        self._trim()

    def _trim(self):
        loop = asyncio.get_running_loop()
        while self.frames:
            expiry, payload = next(iter(self.frames.values()))
            if expiry > loop.time() and len(self.frames) <= _MAX_FRAMES and self.size <= _MAX_BYTES:
                if self.timer is None:
                    self.timer = loop.call_at(expiry, self._expire)
                break
            self.frames.popitem(last=False)
            self.size -= len(payload)

    def _expire(self):
        self.timer = None
        self._trim()  # Also purge during silence or a stalled main socket.

    def close(self):
        self.closed = True
        _streams.pop(self.key, None)
        self.frames.clear()
        self.size = 0
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.worker:
            self.worker.cancel()

    async def _reply(self, socket, start):
        # Snapshot sequence numbers only. Never pin a queue of stale audio
        # through a slow write or chase the main producer indefinitely.
        for seq in list(self.frames):
            if self.closed or not self.active():
                raise ValueError
            if seq < start or seq not in self.frames:
                continue
            expiry, payload = self.frames[seq]
            if expiry <= asyncio.get_running_loop().time():
                continue
            if isinstance(payload, bytes):
                await socket.send_bytes(seq.to_bytes(4, "little") + payload)
            else:
                await socket.send_json({"seq": seq, "delta": payload})
        await socket.send_json({"type": "done"})

    async def pump(self, socket):
        await asyncio.wait_for(socket.send_json({"type": "ready"}), _SEND_TIMEOUT)
        while not self.closed:
            start = await _read(socket, "next")
            now = asyncio.get_running_loop().time()
            while self.requests and self.requests[0] <= now - 1:
                self.requests.popleft()
            if (type(start) is not int or not 0 <= start < 2**32
                    or len(self.requests) >= 10 or not self.active()):
                raise ValueError
            self.requests.append(now)
            await asyncio.wait_for(self._reply(socket, start), _SEND_TIMEOUT)


def register(socket, memory=None):
    """Called on the authenticated primary after ima1 negotiation."""
    if socket.query_params.get("repair") != "1" or len(_streams) >= _MAX_STREAMS:
        return None
    cookies = getattr(socket, "cookies", None)
    cookie = cookies.get(COOKIE_NAME) if isinstance(cookies, Mapping) else None
    if not isinstance(cookie, str) or not cookie:
        return None
    ring = _Ring(cookie, memory.active if memory else lambda: True)
    _streams[ring.key] = ring
    return ring


async def _read(socket, field):
    raw = await socket.receive_text()
    if len(raw) > 128 or not raw.isascii():
        raise ValueError
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {field}:
        raise ValueError
    return data[field]


async def serve(socket):
    # Same require_ws_auth dependency as the main Live route. The nonce is
    # sent in the first message, never in a URL, log or close reason.
    code = 1008
    try:
        await socket.accept()
        key = await asyncio.wait_for(_read(socket, "key"), 5)
        ring = _streams.get(key) if isinstance(key, str) else None
        cookie = socket.cookies.get(COOKIE_NAME)
        if (not ring or not cookie or ring.worker is not None or not ring.active()
                or not hmac.compare_digest(ring.owner, hashlib.sha256(cookie.encode()).digest())):
            return
        ring.worker = asyncio.create_task(ring.pump(socket))
        try:
            await ring.worker
        except asyncio.CancelledError:
            if not ring.closed:
                raise
            code = 1000
        finally:
            ring.worker = None
    except Exception:
        # Malformed, slow, disconnected or unavailable. No sensitive payloads
        # in exceptions or logs, and no effect on the primary connection.
        pass
    finally:
        with suppress(Exception):
            await asyncio.wait_for(socket.close(code=code), 1)
