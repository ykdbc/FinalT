from __future__ import annotations

import asyncio
import json
from uuid import uuid4
from collections import deque
from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedOK

from app.core.config import SECRET_KEYS, get_setting
from app.core.log_bus import log_bus
from app.core import usage
from app.services.router_engine import ROUTER_TOOLS, dispatch_category

router = APIRouter()
REALTIME_VOICES = frozenset({
    "alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar",
})


def _safe_message(exc: Exception) -> str:
    message = str(exc) or type(exc).__name__
    for key in SECRET_KEYS:
        secret = get_setting(key)
        if secret:
            message = message.replace(secret, "[已隐藏]")
    return message[:1000]


class _RealtimeBridge:
    """One reader per socket, plus a serial worker for completed tool batches."""

    def __init__(self, client_ws, openai_ws, *, model="gpt-realtime-2.1"):
        self.client = client_ws
        self.upstream = openai_ws
        self.tool_context_id = uuid4().hex
        self.usage = usage.SessionUsage(self.tool_context_id, model)
        self.ready = False
        self.response_active = False
        self.response_requested = False
        self.speech_active = False
        self.reply_needed = False
        self.tools_pending = 0
        self.batches = asyncio.Queue(maxsize=8)
        self.seen_calls = set()
        self.truncation_events = deque(maxlen=64)
        self.truncation_serial = 0
        self.state_lock = asyncio.Lock()
        self.send_lock = asyncio.Lock()

    async def send(self, event):
        async with self.send_lock:
            await self.upstream.send(json.dumps(event, ensure_ascii=False))

    async def maybe_respond(self):
        async with self.state_lock:
            if (not self.ready or not self.reply_needed or self.speech_active
                    or self.response_active or self.response_requested or self.tools_pending):
                return
            # Reserve before awaiting I/O so simultaneous events cannot each
            # create a new response in the default conversation.
            self.response_requested = True
            self.reply_needed = False
            await self.send({"type": "response.create"})

    async def client_to_openai(self):
        try:
            while True:
                event = json.loads(await self.client.receive_text())
                if not isinstance(event, dict):
                    raise ValueError("无效的语音事件")
                if event.get("type") not in {"input_audio_buffer.append", "conversation.item.truncate"}:
                    raise ValueError("不支持的语音事件")
                if self.ready:
                    if event["type"] == "conversation.item.truncate":
                        self.truncation_serial += 1
                        event["event_id"] = f"bridge_truncate_{self.truncation_serial}"
                        self.truncation_events.append(event["event_id"])
                    await self.send(event)
        except WebSocketDisconnect:
            return

    async def openai_to_client(self):
        deadline = asyncio.get_running_loop().time() + 15
        try:
            while True:
                timeout = None if self.ready else max(0.01, deadline - asyncio.get_running_loop().time())
                raw = await asyncio.wait_for(self.upstream.recv(), timeout=timeout)
                event = json.loads(raw)
                etype = event.get("type")
                if etype in {"response.created", "response.done"}:
                    self.usage.response(event)
                became_ready = False
                if etype == "error":
                    if not self.ready:
                        raise ValueError(event.get("error", {}).get("message", "语音会话配置失败"))
                    # An interruption may race the final audio delta. Let the
                    # browser report a truncation range error without tearing
                    # down an otherwise healthy conversation.
                    error = event.get("error", {})
                    error["message"] = _safe_message(ValueError(error.get("message", "语音服务返回错误")))
                    await self.client.send_json(event)
                    if (error.get("event_id") not in self.truncation_events
                            and error.get("code") != "audio_end_ms_greater_than_audio_duration"):
                        raise ValueError(error.get("message", "语音服务返回错误"))
                    continue
                async with self.state_lock:
                    if etype == "session.updated" and not self.ready:
                        self.ready = True
                        became_ready = True
                    elif etype == "response.created":
                        self.response_active = True
                        self.response_requested = False
                    elif etype == "input_audio_buffer.speech_started":
                        self.speech_active = True
                    elif etype == "input_audio_buffer.speech_stopped":
                        self.speech_active = False
                    elif etype == "input_audio_buffer.committed":
                        self.reply_needed = True
                    elif etype == "response.done":
                        self.response_active = False
                        self.response_requested = False
                        response = event.get("response", {})
                        # Argument completion may also be emitted for a
                        # cancelled response. Execute only completed output.
                        if response.get("status") == "completed":
                            calls = []
                            batch_ids = set()
                            for item in response.get("output", []):
                                call_id = item.get("call_id")
                                if (item.get("type") == "function_call" and call_id not in self.seen_calls
                                        and call_id not in batch_ids):
                                    calls.append(item)
                                    batch_ids.add(call_id)
                            if calls:
                                if len(calls) > 32 or len(self.seen_calls) + len(calls) > 2048:
                                    raise ValueError("本次语音会话的工具调用数量过多，请重新连接")
                                self.batches.put_nowait(calls)
                                self.seen_calls.update(call.get("call_id") for call in calls)
                                self.tools_pending += 1
                await self.client.send_text(raw)
                if became_ready:
                    await self.client.send_json({"type": "bridge.ready"})
                if etype == "response.done" and event.get("response", {}).get("status") == "failed":
                    details = event["response"].get("status_details") or {}
                    raise ValueError((details.get("error") or {}).get("message", "语音模型生成回复失败"))
                await self.maybe_respond()
        except ConnectionClosedOK:
            return

    async def execute_tools(self):
        known_tools = {tool["name"] for tool in ROUTER_TOOLS}
        while True:
            calls = await self.batches.get()
            try:
                for call in calls:
                    call_id = call.get("call_id")
                    if not isinstance(call_id, str) or not call_id:
                        raise ValueError("语音服务返回了无效的工具调用编号")
                    try:
                        name = call.get("name")
                        if name not in known_tools:
                            raise ValueError("未知的语音工具")
                        args = json.loads(call.get("arguments") or "{}")
                        if (not isinstance(args, dict) or not isinstance(args.get("intent"), str)
                                or not args["intent"].strip()):
                            raise ValueError("工具调用缺少完整意图")
                        accounting = usage.scope.set((self.tool_context_id, None))
                        try:
                            result = await dispatch_category(name.removesuffix("_router"), args["intent"], context_id=self.tool_context_id)
                        finally:
                            usage.scope.reset(accounting)
                    except Exception as exc:
                        result = {"ok": False, "error": _safe_message(exc)}
                        await log_bus.emit("ERR", "TOOL", result["error"])
                    await self.send({
                        "type": "conversation.item.create",
                        "item": {"type": "function_call_output", "call_id": call_id,
                                 "output": json.dumps(result, ensure_ascii=False)},
                    })
            finally:
                self.tools_pending -= 1
                self.batches.task_done()
            self.reply_needed = True
            await self.maybe_respond()

    async def run(self):
        tasks = [asyncio.create_task(self.client_to_openai()),
                 asyncio.create_task(self.openai_to_client()),
                 asyncio.create_task(self.execute_tools())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.usage.finish()


@router.websocket("/ws/voice")
async def voice_bridge(client_ws: WebSocket):
    await client_ws.accept()
    close_code = 1000
    try:
        api_key = get_setting("OPENAI_API_KEY")
        if not api_key:
            raise ValueError("请先在接口与密钥配置中填写 OPENAI_API_KEY")
        base = urlsplit(get_setting("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"))
        if base.scheme not in {"http", "https"} or not base.netloc or base.query or base.fragment:
            raise ValueError("OPENAI_BASE_URL 必须是有效的 HTTP(S) API 地址")
        model = get_setting("REALTIME_MODEL", "gpt-realtime-2.1")
        voice = get_setting("REALTIME_VOICE", "alloy")
        if voice not in REALTIME_VOICES:
            raise ValueError("REALTIME_VOICE 音色无效，请在接口与密钥配置中选择支持的语音音色")
        realtime_url = urlunsplit(("wss" if base.scheme == "https" else "ws", base.netloc,
                                  base.path + "/realtime", urlencode({"model": model}), ""))
        # Explicit asyncio implementation keeps additional_headers compatible
        # with websockets 13 as well as newer versions.
        async with connect(realtime_url, additional_headers={"Authorization": f"Bearer {api_key}"},
                           open_timeout=10, close_timeout=3) as openai_ws:
            bridge = _RealtimeBridge(client_ws, openai_ws, model=model)
            await bridge.send({
                "type": "session.update",
                "session": {
                    "type": "realtime", "output_modalities": ["audio"],
                    "instructions": (
                        "你是特斯拉车载中文实时语音助手。执行控车或控家指令前先简短口头确认一句。"
                        "搜到地点后先口头报出前2-3个选项，等车主选定后再下发导航。"
                        "调用分类路由时须传入完整意图、已选地点的名称与坐标及已有查询结果，"
                        "不要只传‘去第一家’等缺少上下文的话。工具报告失败时明确告知，不得声称操作成功。"
                        "工具结果的 data_source 为 cached 时，必须说‘上次记录的电量’，"
                        "并说明 battery_updated_at 对应的记录时间；缺少时间时明确说记录时间未知。"
                        "缓存数据不得称为当前或实时电量，不得由缓存推断车辆当前位置。"
                    ),
                    "audio": {
                        "input": {"format": {"type": "audio/pcm", "rate": 24000},
                                  "turn_detection": {"type": "server_vad", "create_response": False,
                                                     "interrupt_response": True}},
                        "output": {"format": {"type": "audio/pcm", "rate": 24000}, "voice": voice},
                    },
                    "tools": ROUTER_TOOLS, "tool_choice": "auto",
                },
            })
            await log_bus.emit("INFO", "WS", f"语音服务连接已建立 ({model})，等待会话配置确认")
            await bridge.run()
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        close_code = 1011
        message = "语音连接异常: " + _safe_message(exc)
        await log_bus.emit("ERR", "WS", message)
        try:
            await client_ws.send_json({"type": "bridge.error", "error": {"message": message}})
        except Exception:
            pass
    finally:
        try:
            await client_ws.close(code=close_code)
        except Exception:
            pass
        await log_bus.emit("INFO", "WS", "语音会话已断开")
