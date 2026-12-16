"""Meter provider-reported usage only. No prompts, audio, arguments or raw IDs."""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
import hashlib
import logging
import math
import re
import time
from uuid import uuid4

import httpx

from app.core.log_bus import log_bus, redact

# Set only for the lifetime of the relevant tool, including any child tasks.
scope = ContextVar("model_usage_scope", default=("", None))
_TERMINAL = {"completed", "failed", "cancelled", "canceled", "incomplete"}
_LABELS = {
    "live_tool": "Live 选工具", "live_response": "Live 后端回答",
    "live_audio": "Live 语音", "realtime": "Realtime 语音",
    "place_audio": "地名复听", "place_extract": "地名提取",
    "single_place": "单点选址", "trip_destination": "行程选终点",
    "trip_route": "比较路线", "trip_followup": "行程追问",
    "web_search": "网页搜索",
}


def _dict(obj):
    return obj if isinstance(obj, dict) else {}


def _tokens(value):
    return value if type(value) is int and value >= 0 else None


def _seconds(usage):
    seconds = _dict(usage).get("seconds")
    if type(seconds) in (int, float) and 0 <= seconds <= 1e9 and math.isfinite(seconds):
        return seconds
    return None


def counts(usage):
    usage = _dict(usage)
    inp = _tokens(usage.get("input_tokens", usage.get("prompt_tokens")))
    out = _tokens(usage.get("output_tokens", usage.get("completion_tokens")))
    details = _dict(usage.get("input_tokens_details", usage.get("prompt_tokens_details")))
    cached = _tokens(details.get("cached_tokens"))
    if inp is None or (cached is not None and cached > inp):
        cached = None
    total = _tokens(usage.get("total_tokens"))
    if total is None and inp is not None and out is not None:
        total = inp + out
    return dict(input_tokens=inp, cached_tokens=cached,
                uncached_tokens=inp - cached if cached is not None else None,
                output_tokens=out, total_tokens=total, seconds=_seconds(usage))


def _model(name):
    # Only log model identifiers, never a URL, key or arbitrary upstream text.
    if (isinstance(name, str) and re.fullmatch(r"(?:gpt-|o[1-9]|whisper-)[a-zA-Z0-9._-]{0,80}", name)
            and redact(name) == name):
        return name
    return "unknown"


def _id(value):
    if not isinstance(value, str) or not value:
        return uuid4().hex[:16]
    return hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()[:16]


def record(purpose, model, status, usage=None, *, request_id=None, session=None, turn=None,
           started=None, tool=None, http_status=None, delegation=None):
    """Only derived, allowlisted scalar fields can reach either log sink."""
    try:
        if session is None:
            session, turn = scope.get()
        metrics = counts(usage)
        row = dict(purpose=purpose, model=_model(model), status=status, request=_id(request_id), **metrics)
        if session:
            row["session"] = session[:8]
        if turn is not None:
            row["turn"] = turn
        if delegation:
            row["delegation"] = _id(delegation)
        if tool:
            row["tool"] = tool
        if type(http_status) is int:
            row["http_status"] = http_status
        if started is not None:
            row["elapsed_ms"] = max(0, round((time.monotonic() - started) * 1000))

        def fmt(key):
            return metrics[key] if metrics[key] is not None else "未知"

        label = _LABELS.get(purpose, purpose)
        message = f"{label} {row['model']}"
        if tool:
            message += f" {tool}"
        if metrics["seconds"] is not None or purpose == "live_audio":
            message += f" 时长 {fmt('seconds')} 秒"
        if metrics["total_tokens"] is not None or metrics["input_tokens"] is not None:
            message += (f" 输入 {fmt('input_tokens')}（缓存 {fmt('cached_tokens')}，未缓存 {fmt('uncached_tokens')}）"
                        f" 输出 {fmt('output_tokens')} 共 {fmt('total_tokens')} Token")
        elif metrics["seconds"] is None and purpose != "live_audio":
            message += " 用量未返回"
        if status != "completed":
            message += " · " + ("时长未最终确认" if purpose == "live_audio" else status)
        log_bus.record_usage(message, row)
    except Exception:
        # Accounting must not affect a command's outcome or retry behavior.
        logging.getLogger("uvicorn.error").warning("模型用量记录失败")


async def post(client, url, *, purpose, delegation=None, tool_names=(), **kwargs):
    """Preserve the caller's HTTP response, cancellation and error semantics."""
    started = time.monotonic()
    requested = (kwargs.get("json") or kwargs.get("data") or {}).get("model")
    data, status, code = {}, "failed", None
    try:
        response = await client.post(url, **kwargs)
        code = getattr(response, "status_code", None)
        try:
            data = _dict(response.json())
            if response.is_success and data and not data.get("error"):
                value = data.get("status")
                status = value if isinstance(value, str) and value in _TERMINAL else "completed"
        except Exception:
            # Decoding and validation belong to the existing endpoint handler.
            status = "invalid_response"
        return response
    except (httpx.TimeoutException, asyncio.TimeoutError):
        status = "timeout"
        raise
    except asyncio.CancelledError:
        status = "cancelled"
        raise
    finally:
        tool = None
        if tool_names and isinstance(data.get("output"), list):
            tool = next((item["name"] for item in data["output"] if isinstance(item, dict)
                         and item.get("type") == "function_call" and isinstance(item.get("name"), str)
                         and item["name"] in tool_names), None)
        record("live_tool" if tool else purpose, data.get("model") or requested, status,
               data.get("usage"), request_id=data.get("id"), started=started,
               http_status=code, delegation=delegation, tool=tool)


class SessionUsage:
    """One websocket. Voice updates are cumulative; each response is independent."""
    def __init__(self, session, model, backend=None):
        self.session = session
        self.model = model
        self.backend = backend
        self.seen = set()
        self.pending = {}
        self.seconds = None
        self.final = False

    def response(self, event, *, response_id=None, delegation=None, turn=None, tool=None):
        data = _dict(event.get("response"))
        rid = data.get("id") or response_id or event.get("event_id")
        kind = event.get("type")
        if not isinstance(rid, str) or not rid or rid in self.seen:
            return
        if kind == "response.created":
            self.pending.setdefault(rid, (time.monotonic(), turn, delegation))
            return
        status = data.get("status") if kind == "response.done" else kind.removeprefix("response.")
        if kind == "response.done" and not status:
            status = "completed"
        if not isinstance(status, str) or status not in _TERMINAL:
            return
        self.seen.add(rid)
        started, number, group = self.pending.pop(rid, (None, turn, delegation))
        purpose = ("live_tool" if tool else "live_response") if self.backend else "realtime"
        record(purpose, data.get("model") or self.backend or self.model, status,
               data.get("usage"), request_id=rid, session=self.session, turn=number,
               started=started, tool=tool, delegation=group)

    def audio(self, event):
        if self.final:
            return
        value = _seconds(event.get("usage"))
        if value is not None:
            self.seconds = value
        if event.get("type") == "session.closed":
            self.finish(confirmed=value is not None)

    def finish(self, *, confirmed=False):
        if self.final:
            return
        self.final = True
        for rid, (started, turn, delegation) in self.pending.items():
            record("live_response" if self.backend else "realtime", self.backend or self.model,
                   "unfinished", request_id=rid, session=self.session, turn=turn,
                   started=started, delegation=delegation)
        self.pending.clear()
        if self.backend:
            record("live_audio", self.model, "completed" if confirmed else "unconfirmed",
                   {"seconds": self.seconds}, session=self.session)
