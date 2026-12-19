from __future__ import annotations

from copy import deepcopy
import json
import math
import re
import time
import httpx
from app.core.config import text_settings
from app.core import usage
from app.core.log_bus import log_bus
from app.services import baidu_map, home_assistant, tesla, tesla_fleet
from app.services.errors import ServiceError, connection_error, json_response
from app.services.tesla_fleet_catalog import FLEET_ENDPOINTS

ROUTER_TOOLS = [
    {
        "type": "function",
        "name": f"{cat}_router",
        "description": desc,
        "parameters": {
            "type": "object",
            "properties": {"intent": {"type": "string", "description": "用户完整的控制意图"}},
            "required": ["intent"],
        },
    }
    for cat, desc in [
        ("climate", "空调、温度、除霜、座椅加热通风、方向盘加热、宠物/露营/生化防御模式"),
        ("body", "锁车解锁、车窗通风关闭、前后备箱、哨兵、闪灯鸣笛、HomeLink车库门"),
        ("charging", "开关充电口、启停充电、设置电量上限与电流；查询充电记录、发票和充电会话"),
        ("media", "音乐播放暂停、上下首、音量调节"),
        ("navigation", "查车辆位置与电量、百度搜店、查超充空桩、下发单个或多个途经点导航"),
        ("home", "查询或开关家里后大门等智能家居"),
        ("queries", "只读查询 Tesla 车辆列表、车辆实时/缓存状态、温度、电量、位置、车辆公钥配对和规格；绝不修改设置"),
        ("vehicle", "完整 Tesla 车辆命令：空调车身充电媒体导航、座椅方向盘、充电/出发计划、软件更新等；查询状态请用 queries_router"),
        ("energy", "查询及管理 Powerwall、太阳能、能源站点状态、历史、备电、运行模式和充放电设置"),
        ("account", "只读查询 Tesla 账户资料、地区和账户权限信息"),
        ("admin", "Tesla 开发应用伙伴注册、车辆授权管理、车队遥测配置和其他管理接口"),
    ]
]


def _fn(name: str, desc: str, props: dict | None = None, required: list[str] | None = None):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props or {}, "required": required or [], "additionalProperties": False},
        },
    }


CATEGORY_SCHEMAS = {
    "climate": [
        _fn("get_vehicle_climate_state", "只读查询当前车内外温度、空调开关状态及已设温度，不改变任何车辆设置"),
        _fn("auto_conditioning_start", "打开空调"),
        _fn("auto_conditioning_stop", "关闭全车空调（无单独关闭主驾或副驾一侧空调的接口）"),
        _fn("set_temps", "设主副驾温度(C)", {"driver_temp": {"type": "number"}, "passenger_temp": {"type": "number"}}, ["driver_temp", "passenger_temp"]),
        _fn("set_preconditioning_max", "最大除霜", {"on": {"type": "boolean"}}, ["on"]),
        _fn("set_climate_keeper_mode", "0关 1保持 2宠物 3露营", {"climate_keeper_mode": {"type": "integer", "enum": [0, 1, 2, 3]}}, ["climate_keeper_mode"]),
        _fn("set_bioweapon_mode", "生化防御模式", {"on": {"type": "boolean"}}, ["on"]),
        _fn("remote_seat_heater_request", "座椅加热(位置0主驾1副驾，其他座位视车型，档位0-3)", {"seat_position": {"type": "integer", "minimum": 0, "maximum": 8}, "level": {"type": "integer", "enum": [0, 1, 2, 3]}}, ["seat_position", "level"]),
        _fn("remote_seat_cooler_request", "座椅通风(位置1主驾2副驾,档位1-4)", {"seat_position": {"type": "integer", "enum": [1, 2]}, "seat_cooler_level": {"type": "integer", "enum": [1, 2, 3, 4]}}, ["seat_position", "seat_cooler_level"]),
        _fn("remote_steering_wheel_heater_request", "方向盘加热", {"on": {"type": "boolean"}}, ["on"]),
    ],
    "body": [
        _fn("door_lock", "锁车"),
        _fn("door_unlock", "解锁"),
        _fn("window_control", "仅支持四窗同时通风(vent)或全关(close)；不支持单独控制主驾/副驾/左/右某一扇车窗，遇单窗请求勿调用", {"command": {"type": "string", "enum": ["vent", "close"]}}, ["command"]),
        _fn("actuate_trunk", "前后备箱", {"which_trunk": {"type": "string", "enum": ["front", "rear"]}}, ["which_trunk"]),
        _fn("flash_lights", "仅限闪灯寻车（车灯闪一下即灭）；特斯拉官方无常亮/关闭大灯、近光灯、顶灯或转向灯接口，严禁拿此工具冒充开关车灯"),
        _fn("honk_horn", "鸣笛"),
        _fn("set_sentry_mode", "哨兵模式", {"on": {"type": "boolean"}}, ["on"]),
        _fn("trigger_homelink", "HomeLink车库门"),
    ],
    "charging": [
        _fn("charge_port_door_open", "开充电口"),
        _fn("charge_port_door_close", "关充电口"),
        _fn("charge_start", "开始充电"),
        _fn("charge_stop", "停止充电"),
        _fn("set_charge_limit", "充电上限(50-100)", {"percent": {"type": "integer"}}, ["percent"]),
        _fn("set_charging_amps", "充电电流", {"charging_amps": {"type": "integer"}}, ["charging_amps"]),
    ],
    "media": [
        _fn("media_toggle_playback", "播放/暂停"),
        _fn("media_next_track", "下一首"),
        _fn("media_prev_track", "上一首"),
        _fn("media_volume_up", "音量+"),
        _fn("media_volume_down", "音量-"),
        _fn("adjust_volume", "设精确音量(0-11)", {"volume": {"type": "number"}}, ["volume"]),
    ],
    "navigation": [
        _fn("get_vehicle_location_and_battery", "查车辆位置与电量；离线时可能只返回标有时间的上次电量记录，无当前位置"),
        _fn("search_baidu_poi", "百度搜索附近地点，或在用户明确指定的城市/行政区搜索", {"query": {"type": "string"}, "lat": {"type": "number"}, "lon": {"type": "number"}, "radius": {"type": "integer"}, "region": {"type": "string", "description": "仅填写用户明确指定的城市/行政区，不得猜测"}}, ["query", "lat", "lon"]),
        _fn("get_nearby_superchargers", "查附近超充空桩"),
        _fn("start_tesla_navigation", "下发单点或多点导航", {
            "stops": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "lat": {"type": "number"}, "lon": {"type": "number"}}, "required": ["lat", "lon"]}}
        }, ["stops"]),
    ],
    "home": [
        _fn("home_gate_control", "查询或开关后大门", {"action": {"type": "string", "enum": ["status", "open", "close"]}}, ["action"]),
    ],
}

SAFE_TESLA_COMMANDS = {
    t["function"]["name"]
    for cat in ("climate", "body", "charging", "media")
    for t in CATEGORY_SCHEMAS[cat]
    if t["function"]["name"] != "get_vehicle_climate_state"
}


def _is_climate_query(intent: str) -> bool:
    # Give inquiry language a read-only tool set. Even a mistaken model choice
    # cannot turn a temperature/status question into a vehicle mutation.
    return bool(re.search(
        r"查询|查看|读取|查一下|看一下|多少度|几度|温度.*多少|是否|有没有|状态|开着吗|关着吗|"
        r"\b(?:what|check|query|read|status|current|is|are)\b", intent, re.IGNORECASE,
    ))


def _validate(value, schema: dict, path: str = "arguments") -> None:
    expected = schema.get("type")
    matches = {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "boolean": isinstance(value, bool),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
    }
    if expected and not matches.get(expected, False):
        raise ServiceError(f"工具参数 {path} 类型错误，应为 {expected}")
    if "enum" in schema and value not in schema["enum"]:
        raise ServiceError(f"工具参数 {path} 取值不允许")
    if expected in {"integer", "number"}:
        if not math.isfinite(value):
            raise ServiceError(f"工具参数 {path} 必须是有限数值")
        if value < schema.get("minimum", -math.inf) or value > schema.get("maximum", math.inf):
            raise ServiceError(f"工具参数 {path} 超出允许范围")
    if expected == "object":
        props = schema.get("properties", {})
        if any(key not in value for key in schema.get("required", [])):
            raise ServiceError(f"工具参数 {path} 缺少必填项")
        if schema.get("additionalProperties") is False and set(value) - set(props):
            raise ServiceError(f"工具参数 {path} 包含未定义字段")
        for key, item in value.items():
            if key in props:
                _validate(item, props[key], f"{path}.{key}")
    if expected == "array":
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", math.inf):
            raise ServiceError(f"工具参数 {path} 数量超出允许范围")
        for index, item in enumerate(value):
            _validate(item, schema.get("items", {}), f"{path}[{index}]")


# Validate model arguments before they can reach a real integration.
for _tools in CATEGORY_SCHEMAS.values():
    for _tool in _tools:
        _params = _tool["function"]["parameters"]
        for _name, _schema in _params["properties"].items():
            if _name == "percent":
                _schema.update(minimum=50, maximum=100)
            elif _name == "charging_amps":
                _schema.update(minimum=0)
            elif _name == "volume":
                _schema.update(minimum=0, maximum=11)
            elif _name == "radius":
                _schema.update(minimum=1, maximum=50000)
            elif _name == "lat":
                _schema.update(minimum=-90, maximum=90)
            elif _name == "lon":
                _schema.update(minimum=-180, maximum=180)
            elif _name == "stops":
                _schema.update(minItems=1, maxItems=8)
                _schema["items"]["additionalProperties"] = False
                _schema["items"]["properties"]["lat"].update(minimum=-90, maximum=90)
                _schema["items"]["properties"]["lon"].update(minimum=-180, maximum=180)


for _category, _fleet_tools in tesla_fleet.category_tools().items():
    CATEGORY_SCHEMAS.setdefault(_category, []).extend(_fleet_tools)


def _is_read_only_intent(intent: str) -> bool:
    return bool(re.search(r"查询|查看|读取|查一下|看一下|多少度|几度|是否|有没有|开着吗|关着吗|"
                          r"\b(?:what|check|query|read|status|current|is|are)\b", intent, re.I))


def _is_query_tool(name: str) -> bool:
    return name in {"get_vehicle_climate_state", "get_vehicle_location_and_battery", "get_nearby_superchargers", "search_baidu_poi"} or tesla_fleet.is_query_tool(name)


def _expects_control(category: str, intent: str) -> bool:
    # This is a completion check, never permission to run an operation. A read
    # succeeding must not make an explicit control request look completed.
    return category in {"climate", "body", "charging", "media", "vehicle", "home", "energy", "admin"} and not (
        _is_climate_query(intent) if category == "climate" else _is_read_only_intent(intent)
    )


def _command_name(name: str) -> str:
    return name.removeprefix("fleet_vehicle_")


def _temperature_words(intent: str) -> str:
    # Use the same Chinese decimals and half-degree syntax as the direct path.
    from app.services.voice_actions import clean, _numbers
    return _numbers(clean(intent)) if re.search(r"[\u4e00-\u9fff]", intent) else intent


def _validate_action_intent(name: str, intent: str, arguments: dict | None = None,
                            *, delegated_media: bool = False) -> None:
    """Enforce API/hardware parameter invariants without full-sentence regex gating."""
    command = _command_name(name)
    args = arguments or {}
    if command in {"start_tesla_navigation", "navigation_gps_request", "navigation_request",
                   "navigation_waypoints_request", "navigation_sc_request"}:
        raise ServiceError("导航须用本次会话的地图结果自动选址，不能使用模型编造的地点或坐标")
    if command == "set_temps":
        for key in ("driver_temp", "passenger_temp"):
            val = args.get(key)
            if val is None or type(val) not in (int, float) or not 15 <= val <= 28 or val * 2 % 1:
                raise ServiceError("温度参数超出 15–28°C 或非半度步进；未发送温控操作")
    if command == "adjust_volume":
        vol = args.get("volume")
        if vol is None or type(vol) not in (int, float) or not 0 <= vol <= 11:
            raise ServiceError("音量参数超出 0–11 范围，未调节")
    if command == "window_control" and args.get("command") == "close":
        # Model-supplied coordinates have no trusted user-location origin.
        # Only the direct path may use browser-provided geolocation.
        raise ServiceError("关闭车窗需要浏览器提供用户当前位置，不能使用车辆坐标或模型填写的坐标；未发送关窗操作")


def _validate_plan(planned: list, intent: str) -> None:
    mutations = [name for _, name, _ in planned if not _is_query_tool(name)]
    canonical = [_command_name(name) for name in mutations]
    if len(canonical) != len(set(canonical)):
        raise ServiceError("控制计划包含重复操作，未发送任何控制命令")
    for _, name, args in planned:
        if not _is_query_tool(name):
            _validate_action_intent(name, intent, args)


async def _execute(fn: str, args: dict, *, context_id: str | None = None, intent: str = "") -> dict:
    if not _is_query_tool(fn):
        _validate_action_intent(fn, intent, args)
    if fn.startswith("fleet_"):
        return await tesla_fleet.execute(fn.removeprefix("fleet_"), args, context_id=context_id, request_intent=intent)
    if fn == "get_vehicle_climate_state":
        return await tesla.get_climate_state()
    if fn == "get_vehicle_location_and_battery":
        return await tesla.get_location_and_battery()
    if fn == "search_baidu_poi":
        region = args.get("region", "").strip()
        options = {"region": region} if region else {}
        return await baidu_map.search_poi(args["query"], args["lat"], args["lon"], args.get("radius", 3000), **options)
    if fn == "get_nearby_superchargers":
        return await tesla.get_nearby_superchargers()
    if fn == "start_tesla_navigation":
        return await tesla.start_navigation(args["stops"])
    if fn == "home_gate_control":
        return await home_assistant.control_gate(args["action"])
    if fn in SAFE_TESLA_COMMANDS:
        if fn == "trigger_homelink":
            location = await tesla.get_location_and_battery()
            if location.get("lat") is None or location.get("lon") is None:
                raise ServiceError("此操作需要车辆当前位置，但车辆没有返回有效坐标")
            args = {**args, "lat": location["lat"], "lon": location["lon"]}
        if fn in {"door_unlock", "actuate_trunk", "trigger_homelink", "window_control"}:
            return await tesla_fleet.execute("vehicle_" + fn, args, context_id=context_id, request_intent=intent)
        return await tesla.call_command(fn, args)
    raise ServiceError("工具不在允许的命令列表中")


_ROUTER_INSTRUCTIONS = (
    "按完整意图选择工具，最多三轮。参数、ID和坐标仅取自用户或工具结果，不猜测。"
    "能源站点先查products，账单先取充电历史的invoices.contentId。"
    "查询只读，查温度或空调用get_vehicle_climate_state。仅明确要求才查名下车辆或执行控制。"
    "必要查询后再执行控制或说明无法完成，不能把查询当控制成功。复合控制一次依序提交，勿重复。"
    "不得把单窗、单侧或指定开度改成全窗通风，开门改成解锁，单门改成整车解锁。"
    "需确认的操作仅创建待确认项。遇confirmation_required用中文复述操作和参数，须用户说出“确认执行 六位编号”，"
    "严禁代填、自动确认或换参数重试。不提供删除用户数据、修改PIN。"
    "data_source=cached时电量仅为历史记录，说明battery_updated_at或时间未知，不推测当前位置。"
    "附近搜索缺坐标先查车辆实际位置，指定地区保留region。地点路线由上层地图自动选址，只查不发，未匹配不报成功。"
    "公共资料和天气由上层联网，不用私人数据或地图兜底。"
)


def _model_catalog(tools):
    """Factor out identical notes only after the category and read-only filters.

    The full definitions remain authoritative for validation. Keep every tool,
    constraint and endpoint-specific limitation in the model's view.
    """
    compact = deepcopy(tools)
    fields = {}
    endpoints = []
    for tool in compact:
        fn = tool["function"]
        name = fn["name"]
        endpoints.append(FLEET_ENDPOINTS.get(name[6:], {}) if name.startswith("fleet_") else {})
        params = fn["parameters"]
        if params.get("required") == []:
            del params["required"]
        for key, spec in params["properties"].items():
            spec.pop("example", None)
            fields.setdefault(key, []).append(spec)

    notes = [_ROUTER_INSTRUCTIONS]
    for name, specs in fields.items():
        description = specs[0].get("description")
        if len(specs) > 1 and description and all(s.get("description") == description for s in specs):
            notes.append(f"{name}：{description}")
            for spec in specs:
                del spec["description"]

    # In particular, all energy tools repeat the same eligibility statement.
    shared = [line for line in endpoints[0].get("limitations", ()) if len(endpoints) > 1
              and all(line in ep.get("limitations", ()) for ep in endpoints[1:])]
    notes.extend(shared)
    for tool, endpoint in zip(compact, endpoints):
        if not endpoint:
            continue
        title = endpoint["description_zh"]
        detail = [s for s in endpoint.get("limitations", ()) if s not in shared and s.rstrip("。") != title]
        if endpoint.get("requires_confirmation"):
            title += "（需确认）"
        # Retain link labels such as the name of a prerequisite command.
        desc = "；".join([title, *detail])
        tool["function"]["description"] = re.sub(r"\[([^]\n]+)\]\((?:/docs/|https?://|#)[^)]*\)", r"\1", desc)
    return compact, "\n".join(notes)


async def dispatch_category(category: str, intent: str, context_id: str | None = None, *, model_only=False) -> dict:
    tools = CATEGORY_SCHEMAS.get(category)
    if not tools or not isinstance(intent, str) or not intent.strip():
        return {"ok": False, "error": "未知指令分类或控制意图为空", "executed": []}
    if not model_only:
        from app.services.voice_actions import route_direct
        direct = await route_direct(category, intent, context_id)
        if direct is not None:
            return direct
    from app.services.navigation_session import route_navigation, is_navigation_request
    navigation = await route_navigation(category, intent, context_id)
    if navigation is not None:
        return navigation
    if category == "navigation" and context_id and (is_navigation_request(intent)
            or re.search(r"规划.{0,8}[线線路]|(?:发|传|推送).{0,8}车机|导航(?:到|去|至)|导航路线", intent)):
        return {"ok": False, "category": "navigation", "executed": [], "navigation_sent": False,
                "error": "没有匹配到可确认的目的地，未发送导航。"}
    expects_control = _expects_control(category, intent)
    if category == "climate" and _is_climate_query(intent):
        tools = [tool for tool in tools if tool["function"]["name"] == "get_vehicle_climate_state"]
    elif category in {"queries", "vehicle", "energy", "account", "admin", "charging"} and _is_read_only_intent(intent):
        tools = [tool for tool in tools if tesla_fleet.is_query_tool(tool["function"]["name"])]
        if not tools:
            return {"ok": False, "error": "此请求是只读查询，请使用 queries_router 查询车辆数据，不能调用修改设置的接口", "executed": []}
    t0 = time.perf_counter()
    await log_bus.emit("TOOL", "ROUTER", f"进入分类 [{category}] -> 意图: {tesla_fleet.redact(intent)}")
    schemas = {tool["function"]["name"]: tool["function"]["parameters"] for tool in tools}
    model_tools, instructions = _model_catalog(tools)
    messages = [
        {"role": "system", "content": instructions},
        {"role": "user", "content": intent},
    ]
    executed = []
    seen_queries = set()
    terminal_reads = {"get_vehicle_climate_state", "get_nearby_superchargers", "search_baidu_poi"}
    try:
        base_http, api_key, model = text_settings()
        if not api_key:
            raise ServiceError("请先配置文本模型服务的 API 密钥")
        async with httpx.AsyncClient(timeout=15) as client:
            for turn in range(3):
                try:
                    resp = await usage.post(
                        client, f"{base_http}/chat/completions", purpose="router_" + category,
                        headers={"Authorization": f"Bearer {api_key}"},
                        json={
                            "model": model,
                            "temperature": 0,
                            "messages": messages,
                            "tools": model_tools,
                            # A misrouted public question need not call a private Fleet endpoint.
                            "tool_choice": "auto" if executed or (model_only and category == "queries") else "required",
                        },
                    )
                except httpx.RequestError as exc:
                    raise connection_error("OpenAI 路由") from exc
                data = json_response(resp, "OpenAI 路由")
                if not isinstance(data, dict) or data.get("error"):
                    raise ServiceError("OpenAI 路由返回业务错误")
                choices = data.get("choices")
                if not isinstance(choices, list) or not choices or not isinstance(choices[0].get("message"), dict):
                    raise ServiceError("OpenAI 路由响应缺少有效结果")
                message = choices[0]["message"]
                tool_calls = message.get("tool_calls") or []
                if not tool_calls and not executed and model_only and category == "queries":
                    return {"ok": False, "executed": [], "error": "没有适用的私人车辆查询。公开资料请使用 search_web。"}
                if not isinstance(tool_calls, list) or (not tool_calls and not executed):
                    raise ServiceError("OpenAI 路由没有返回可执行工具")
                if not tool_calls:
                    break
                planned = []
                duplicate_query = False
                for tc in tool_calls:
                    if not isinstance(tc, dict) or not isinstance(tc.get("function"), dict):
                        raise ServiceError("OpenAI 路由工具格式无效")
                    fn = tc["function"].get("name")
                    if fn not in schemas:
                        raise ServiceError("OpenAI 路由返回了当前分类不允许的工具")
                    try:
                        args = json.loads(tc["function"].get("arguments") or "{}")
                    except (ValueError, TypeError) as exc:
                        raise ServiceError("OpenAI 路由返回了无效的工具参数 JSON") from exc
                    (tesla_fleet.validate if fn.startswith("fleet_") else _validate)(args, schemas[fn])
                    signature = (fn, json.dumps(args, sort_keys=True, ensure_ascii=False))
                    if _is_query_tool(fn) and signature in seen_queries:
                        duplicate_query = True
                        break
                    planned.append((tc, fn, args))
                if duplicate_query:
                    break
                _validate_plan(planned, intent)
                messages.append({"role": "assistant", "content": message.get("content"), "tool_calls": tool_calls})
                failed = False
                for tc, fn, args in planned:
                    if _is_query_tool(fn):
                        seen_queries.add((fn, json.dumps(args, sort_keys=True, ensure_ascii=False)))
                    try:
                        res = await _execute(fn, args, context_id=context_id, intent=intent)
                    except ServiceError as exc:
                        res = {"ok": False, "error": str(exc)}
                    except Exception as exc:
                        # Do not expose request URLs or credentials in unexpected errors.
                        res = {"ok": False, "error": f"工具调用异常 ({type(exc).__name__})"}
                    ok = isinstance(res, dict) and not res.get("error") and res.get("ok") is not False
                    cost_ms = int((time.perf_counter() - t0) * 1000)
                    res = tesla_fleet.redact(res, include_location=False)
                    # Partial lookup success is not a command receipt. Never dump
                    # full vehicle/location data or live confirmation codes to logs.
                    summary = {"ok": ok, "data_source": res.get("data_source")}
                    if res.get("error"):
                        summary["error"] = tesla_fleet.redact(str(res["error"])[:200])
                    await log_bus.emit("OK" if ok else "ERR", category.upper(), f"{fn} -> {cost_ms}ms | {summary}")
                    executed.append({"command": fn, "args": tesla_fleet.redact(args), "result": res})
                    messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": json.dumps(res, ensure_ascii=False, separators=(",", ":"))})
                    if not ok:
                        failed = True
                        break
                # Complete the one validated plan in order. Never ask the model
                # to re-plan after a submitted mutation, failure or confirmation.
                if failed or any(not _is_query_tool(fn) for _, fn, _ in planned) or (
                        not expects_control and any(fn in terminal_reads for _, fn, _ in planned)):
                    break
    except ServiceError as exc:
        await log_bus.emit("ERR", "ROUTER", str(exc))
        return {"ok": False, "category": category, "error": str(exc), "executed": executed}
    except Exception as exc:
        error = f"路由响应处理失败 ({type(exc).__name__})"
        await log_bus.emit("ERR", "ROUTER", error)
        return {"ok": False, "category": category, "error": error, "executed": executed}
    ok = bool(executed) and all(not item["result"].get("error") and item["result"].get("ok") is not False for item in executed)
    result = {"ok": ok, "category": category, "executed": executed}
    if executed and executed[-1]["result"].get("confirmation_required"):
        result.update(confirmation_required=True, message=executed[-1]["result"]["message"])
        return result
    if expects_control and not any(not _is_query_tool(item["command"]) for item in executed):
        result.update(ok=False, control_executed=False,
                      error="只完成了查询，尚未发送您要求的控制命令；不能声称已调整车辆")
        await log_bus.emit("ERR", "ROUTER", result["error"])
        return result
    if not ok:
        result["error"] = "一个或多个工具执行失败，请检查各项结果，勿直接重复操作"
    elif any(_command_name(item["command"]) == "set_temps" for item in executed):
        from app.services.voice_actions import _verify_settings
        args = next(item["args"] for item in executed if _command_name(item["command"]) == "set_temps")
        result.update(await _verify_settings({k: args[k] for k in ("driver_temp", "passenger_temp")},
                      start_requested=any(_command_name(item["command"]) == "auto_conditioning_start" for item in executed)))
    return result
