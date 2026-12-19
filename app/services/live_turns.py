"""Coordinate verified early reads with Live's delegated function calls."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.services import tesla, voice_actions
from app.services.errors import SearchSuperseded, ServiceError
from app.services.live_tools import CONTROLS, validate_args
from app.services.navigation_session import is_navigation_request, route_ai_navigation
from app.services.router_engine import _validate_action_intent

logger = logging.getLogger("uvicorn.error")


def _spoken_value(data, field, label, unit):
    value = data.get(field)
    if type(value) in (float, int):
        return f"{label}{value:g}{unit}"
    return ""


def spoken_read(kind, request, result):
    """Only factual, scalar readings. Never inject untrusted response text."""
    if not result.get("ok") or not result.get("executed"):
        return ""
    data = result["executed"][0]["result"]
    prefix = ""
    suffix = ""
    if data.get("data_source") == "cached":
        stamp = data.get("climate_updated_at") or data.get("battery_updated_at")
        when = "时间未知"
        if isinstance(stamp, str):
            try:
                china = timezone(timedelta(hours=8))
                local = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(china)
                day = "今天" if local.date() == datetime.now(china).date() else f"{local.month}月{local.day}日"
                when = f"{day}{local.hour}点{local.minute:02d}分"
            except (ValueError, OverflowError):
                pass
        prefix = "上次记录，"
        suffix = f"，{when}。车没响应，实时值未知"
    elif data.get("data_source") != "live":
        return ""
    if kind == "climate":
        state = data["climate_state"]
        if re.search("设置|调到|目标|设定|主驾|副驾", request):
            fields = (("driver_temp_setting", "主驾设定"), ("passenger_temp_setting", "副驾设定"))
        elif re.search("车内外|车内和车外", request):
            fields = (("inside_temp", "车内"), ("outside_temp", "车外"))
        elif re.search("车外|外面|室外", request):
            fields = (("outside_temp", "车外"),)
        elif "空调" in request and "温度" not in request:
            # A degrees question may refer to either the measured temperature
            # or the setpoint. Let Live answer it from the complete read.
            if "度" in request or "多少" in request:
                return ""
            on = state.get("is_climate_on")
            return prefix + ("空调开着" if on else "空调已关闭") + suffix if isinstance(on, bool) else ""
        else:
            fields = (("inside_temp", "车内"),)
        values = [_spoken_value(state, key, label, "度") for key, label in fields]
    elif kind == "battery":
        values = []
        if not re.search("续航|多远|公里", request) or "电量" in request:
            values.append(_spoken_value(data, "battery_level", "剩余电量", "%"))
        if re.search("续航|多远|公里", request):
            values.append(_spoken_value(data, "battery_range_km", "表显续航约", "公里"))
    else:
        return ""
    return prefix + "，".join(values) + suffix if all(values) else ""


@dataclass
class Turn:
    number: int
    text: str = ""
    end_ms: int | None = None
    updated: float = 0
    lookup: asyncio.Task | None = None
    announced: bool = False
    claimed: bool = False
    handled: bool = False
    first_text: bool = False
    trip_prefix: str = ""
    start_ms: int | None = None
    clip_start_ms: int | None = None
    navigation_claimed: bool = False
    reply_text: str = ""
    rechecked: bool = False
    executed_actions: set[str] = field(default_factory=set)


def _trip_words(turn, args):
    """Use adjacent unconsumed speech only if it supplies a missing place in this tool call."""
    if not turn.trip_prefix:
        return turn.text.strip()
    def canonical(value):
        return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", value).casefold())
    before = canonical(turn.trip_prefix)
    current = canonical(turn.text)
    names = [args["destination"], args.get("region", "")]
    names.extend(stop["query"] for stop in args["stops"])
    for name in names:
        key = canonical(name)
        if len(key) >= 2 and key not in current and key in (before + current):
            return (turn.trip_prefix + turn.text).strip()
    return turn.text.strip()


def _trip_history(turn, speech, history):
    """Omit only the adjacent fragments already joined into this exact request."""
    if speech == turn.text.strip():
        return history
    prefix = turn.trip_prefix.rstrip()
    while history and prefix and history[-1] and prefix.endswith(history[-1]):
        prefix = prefix[:-len(history[-1])].rstrip()
        history = history[:-1]
    return history


class LiveTurns:
    """Transcript fragments can initiate GETs only. Writes require a completed tool call."""
    def __init__(self, send, session_id):
        self.send = send
        self.session_id = session_id[:8]
        self.current = Turn(0)
        self.delegations = {}
        self.tasks = set()
        self.previous_setpoint = None
        self.previous_speech = ""
        self.previous_at = 0.0
        self.place_history = ()
        self.memory = None

    def resume(self, memory):
        # Restore language context only. A connection starts with an empty
        # current turn, no pending confirmation codes and no executable work.
        self.memory = memory
        self.place_history = memory.user_history()[-12:]
        if self.place_history:
            self.previous_speech = self.place_history[-1]
            self.previous_at = time.monotonic()

    def active(self):
        return self.memory is None or self.memory.active()

    def _remember_climate(self, turn, raw, kind, result):
        if (kind != "climate" or not result or not result.get("ok") or not result.get("executed")
                or not re.search("设置|设定|目标|调到", raw)
                or re.search("主驾|副驾|司机|乘客|左侧|右侧", raw)):
            return
        data = result["executed"][0]["result"]
        state = data.get("climate_state") or {}
        if data.get("data_source") == "live" and all(
                type(state.get(side + "_temp_setting")) in (int, float) for side in ("driver", "passenger")):
            self.previous_setpoint = (turn.number, time.monotonic())

    def observe(self, event):
        typ = event.get("type")
        turn = self.current
        if typ == "session.delegation.created":
            identity = (event.get("delegation") or {}).get("id")
            if identity:
                self.delegations[identity] = turn
                if len(self.delegations) > 32:
                    self.delegations.pop(next(iter(self.delegations)))
            return
        if typ == "session.output_transcript.delta":
            if isinstance(event.get("delta"), str):
                turn.reply_text = (turn.reply_text + event["delta"])[-300:]
            if turn.updated and not turn.first_text:
                turn.first_text = True
                logger.info("live session=%s turn=%s last_input_to_caption_ms=%s", self.session_id, turn.number,
                            round((time.monotonic() - turn.updated) * 1000))
        if typ != "session.input_transcript.delta" or not isinstance(event.get("delta"), str):
            return
        delta = event["delta"]
        if not voice_actions.clean(delta).strip("?？") and (not turn.text or turn.handled or turn.lookup):
            return
        now = time.monotonic()
        start = event.get("start_ms")
        gap = (start - turn.end_ms if type(start) is int and type(turn.end_ms) is int
               else (now - turn.updated) * 1000)
        if not turn.text or gap > 950 or turn.handled or (turn.announced and gap > 350):
            if turn.lookup and not turn.claimed and not turn.lookup.done():
                turn.lookup.cancel()
            # A pause can split one spoken itinerary, including when the network
            # delays a delta. Never let another tool consume an earlier segment.
            prefix = ""
            if (turn.text and 0 <= gap <= 6000 and not turn.handled and not turn.claimed
                    and not turn.announced and not turn.first_text and not turn.lookup
                    and now - turn.updated <= 8):
                prefix = (turn.trip_prefix + turn.text)[-700:]
            if turn.text.strip():
                self.previous_speech = (turn.trip_prefix + turn.text)[-700:]
                self.previous_at = turn.updated
                self.place_history = (*self.place_history[-11:], turn.text.strip())
            # Live can timestamp the first delta after the start of speech.
            # Preserve the lead-in but never take speech from the prior turn.
            clip_start = None
            if type(start) is int and start >= 0:
                floor = turn.end_ms + 150 if type(turn.end_ms) is int else 0
                clip_start = min(start, max(floor, start - 850))
            turn = self.current = Turn(turn.number + 1, trip_prefix=prefix, start_ms=start,
                                       clip_start_ms=clip_start)
        elif turn.lookup and not turn.claimed and not turn.lookup.done():
            turn.lookup.cancel()
        turn.text = (turn.text + delta)[-700:]
        turn.end_ms = event.get("end_ms")
        turn.updated = now
        kind = voice_actions.read_kind(turn.text)
        if (kind in ("climate", "battery") and not turn.claimed and not turn.announced
                and re.search(r"车|空调|电池|电量|续航|多少电|主驾|副驾", turn.text)):
            turn.lookup = asyncio.create_task(self._prefetch(turn, turn.text, kind))
            self.tasks.add(turn.lookup)
            turn.lookup.add_done_callback(self.tasks.discard)
        elif not turn.claimed:
            turn.lookup = None

    async def _prefetch(self, turn, text, kind):
        try:
            await asyncio.sleep(0.26)
            if not self.active() or turn.text != text or self.current is not turn:
                return
            start = time.monotonic()
            flag = tesla.early_read.set(True)
            try:
                result = await voice_actions.read_vehicle(kind)
            finally:
                tesla.early_read.reset(flag)
            if not result or turn.text != text or turn is not self.current:
                return
            spoken = spoken_read(kind, text, result)
            if spoken:
                self._remember_climate(turn, text, kind, result)
                await self.send({"type": "session.commentary.append", "delegation_id": None,
                                 "event_id": f"read_{self.session_id}_{turn.number}",
                                 "content": spoken + "。"})
                turn.announced = True
            logger.info("live session=%s turn=%s read=%s elapsed_ms=%s early=%s", self.session_id, turn.number, kind,
                        round((time.monotonic() - start) * 1000), turn.announced)
            return result
        except Exception as exc:
            logger.warning("early read failed (%s)", type(exc).__name__)

    async def close(self):
        pending = list(self.tasks)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def route(self, dispatch, context_id, category, intent, turn, *, tool_args=None, multi=False):
        """Reconcile the request with the original wording before allowing a control."""
        from app.services import navigation_session as navigation
        if not self.active():
            raise ServiceError("语音连接已切换，未执行旧请求")
        nav_id = self.memory.context_id if self.memory else context_id
        def _nav_interrupted():
            if turn is self.current:
                return False
            newer = (self.current.text or "").strip()
            if not newer:
                return False
            if self.current.navigation_claimed:
                return True
            return bool(re.search(r"取消|别导|不要导|不去|算了|停止导航|换个|改去|改到|导航|路线|行程", newer))

        def owns_navigation():
            return self.active() and (turn.navigation_claimed or turn is self.current or not _nav_interrupted())
        token = navigation.current_request.set(navigation.Request(turn, owns_navigation))
        try:
            return await self._route(dispatch, context_id, category, intent, turn, tool_args, nav_id, multi=multi)
        finally:
            navigation.current_request.reset(token)

    async def _route(self, dispatch, context_id, category, intent, turn, tool_args, nav_id, *, multi=False):
        raw = turn.text.strip()
        if not raw or not turn.number:
            raise ServiceError("未取得本次语音原话，未执行操作，请重新说一遍")
        if not self.active():
            raise ServiceError("语音连接已断开，未执行操作")
        _noise_turn = (
            turn is not self.current
            and bool(re.fullmatch(r"[\s\[\]()（）.,，。!！?？嗯啊哦呃哈]*|\[?breath\]?", (self.current.text or "").strip(), re.I))
        )
        if (turn is not self.current and not _noise_turn) or (not multi and time.monotonic() - turn.updated > 60):
            raise ServiceError("请求已过期或被新的语音替代，未重复操作")
        if turn.handled:
            raise ServiceError("原请求已处理，未重复操作")
        action_key = None
        if multi:
            action_key = json.dumps([category, tool_args if tool_args is not None else intent],
                                    ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if action_key in turn.executed_actions:
                raise ServiceError("同一动作已在本轮执行，未重复操作")
        if category == "search_web":
            # Isolate public data from private integrations, including on tool
            # failure. Only the model's standalone public query leaves here.
            turn.handled = turn.claimed = True
            if turn.lookup and not turn.lookup.done():
                turn.lookup.cancel()
            validate_args(category, tool_args)
            query = tool_args["query"].strip()
            if not query:
                raise ServiceError("缺少公开检索主题")
            from app.services.public_search import search_web
            result = await search_web(query)
            if turn is not self.current:
                raise SearchSuperseded(f"第{turn.number}轮检索完成，当前为第{self.current.number}轮，结果未转交 Live")
            return result
        if tool_args is not None:
            validate_args(category, tool_args)
        prefetch_kind = voice_actions.read_kind(raw)
        kind = (tool_args["kind"] if category == "read_vehicle" and tool_args is not None
                else prefetch_kind if tool_args is None else None)
        if kind:
            # A structured read can only read. A navigation reference in the
            # surrounding speech must not override Live's selected vehicle field.
            if tool_args is None and is_navigation_request(raw):
                raise ServiceError("规划路线需要地点工具，查询车况不能完成导航，尚未发送")
            turn.claimed = True
            result = await turn.lookup if kind == prefetch_kind and turn.lookup and not turn.lookup.cancelled() else None
            if turn is not self.current or turn.text.strip() != raw:
                raise ServiceError("原问题已改变，请忽略之前的查询")
            if result is None:
                result = await voice_actions.read_vehicle(kind)
            self._remember_climate(turn, raw, kind, result)
            if turn.announced and kind == prefetch_kind:
                return {"ok": True, "already_announced": True,
                        "message": "结果已经直接发给语音端。结束本次工具处理，不复述，不再次查询。"}
            return result
        if tool_args is not None:
            # Actions always come from a completed model tool call. The
            # transcript is independent evidence, not an alternative command.
            if multi:
                turn.executed_actions.add(action_key)
            else:
                turn.handled = True
            if category == "end_conversation":
                return {"ok": True, "end_conversation": True}
            if category == "remember_preference":
                from app.services import user_memory
                return user_memory.remember(tool_args["category"], tool_args["key"], tool_args["value"])
            if category == "forget_preference":
                from app.services import user_memory
                return user_memory.forget(tool_args["category"], tool_args["key"])
            if category in {"navigate_place", "plan_trip", "send_planned_trip", "last_navigation"}:
                context_id = nav_id
            if category == "last_navigation":
                from app.services.navigation_session import last_navigation
                return await last_navigation(context_id, tool_args["action"])
            if category == "navigate_place" or (category == "plan_trip" and not tool_args.get("stops")):
                from app.services.trip_planner import discard_trip
                params = tool_args
                if category == "plan_trip":
                    params = {"mode": "navigate" if tool_args["send"] else "search",
                              "query":tool_args["destination"], "region":tool_args.get("region",""),
                              "initials":tool_args.get("initials","")}
                discard_trip(context_id)
                previous = self.previous_speech if time.monotonic() - self.previous_at <= 60 else ""
                logger.info("live single destination tool=%s mode=%s region=%s context=%s",
                            category, params["mode"], bool(params.get("region")), bool(previous))
                def _still_current():
                    if not self.active():
                        return False
                    if turn is self.current:
                        return turn.text.strip() == raw
                    newer = (self.current.text or "").strip()
                    if self.current.navigation_claimed:
                        return False
                    if newer and re.search(r"取消|别导|不要导|不去|算了|停止导航|换个|改去|改到|导航|路线|行程", newer):
                        return False
                    return True
                return await route_ai_navigation(raw, context_id,
                    previous=previous, place_history=self.place_history,
                    still_current=_still_current, **params)
            if category == "send_planned_trip":
                from app.services.trip_planner import send_planned_trip
                return await send_planned_trip(
                    raw, context_id,
                    still_current=lambda: self.active() and (turn is self.current and turn.text.strip() == raw or (turn is not self.current and not self.current.navigation_claimed and not re.search(r"取消|别导|不要导|不去|算了|停止导航|换个|改去|改到|导航|路线|行程", (self.current.text or "").strip()))),
                    destination=tool_args.get("destination", ""),
                    region=tool_args.get("region", ""),
                )
            if category == "plan_trip":
                from app.services.trip_planner import plan_trip
                speech = _trip_words(turn, tool_args)
                logger.info("trip input turn=%s segment_chars=%s request_chars=%s draft_stops=%s",
                            turn.number, len(raw), len(speech), len(tool_args["stops"]))
                return await plan_trip(speech, context_id, place_history=_trip_history(turn, speech, self.place_history),
                    still_current=lambda: self.active() and (turn is self.current and turn.text.strip() == raw or (turn is not self.current and not self.current.navigation_claimed and not re.search(r"取消|别导|不要导|不去|算了|停止导航|换个|改去|改到|导航|路线|行程", (self.current.text or "").strip()))), **tool_args)
            if category in {"set_cabin_temperature", "start_and_set_cabin_temperature"}:
                plan = voice_actions.build_temperature_plan(
                    start_ac=category == "start_and_set_cabin_temperature", **tool_args)
                return await voice_actions.execute_plan("climate", raw, plan, context_id=context_id)
            if category not in CONTROLS:
                raise ServiceError("未开放此控制工具")
            return await voice_actions.execute_plan(CONTROLS[category], raw, [(category, tool_args)],
                                                    context_id=context_id)
        original = voice_actions.clean(raw)
        if is_navigation_request(raw):
            category, intent = "navigation", raw
        elif category not in {"queries", "account"}:
            # Do not let a paraphrase lose a negation, side, temperature, or
            # an ordinal POI selection. The router plans from the user's words.
            intent = raw
            if re.match(r"^(?:导航到|导航去|带我去|前往|去第|选第|选择第|先去第|先到第)", original):
                category = "navigation"
        else:
            if voice_actions.parse_control(raw):
                raise ServiceError("只收到查询工具请求，未发送控制命令")
            intent = raw
            if re.fullmatch(r"(?:查一下|查询|查找|查|找一下|搜索|找)(?:附近|周边|最近)(?:的)?(?:特斯拉)?(?:超级充电站|超充站|超充)(?:空桩)?[？?]?", original):
                category = "navigation"
        if category not in {"queries", "account"}:
            if turn is not self.current or turn.handled:
                raise ServiceError("原请求已处理或被新的语音替代，未重复操作")
            if multi:
                turn.executed_actions.add(action_key)
            else:
                turn.handled = True
        return await dispatch(category, intent, context_id=nav_id if category == "navigation" else context_id)
