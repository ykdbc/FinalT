"""Strict dispatch for the documented Fleet API catalog.

The model chooses a named endpoint and schema-checked arguments. It never supplies
a URL, HTTP method, host, transport, or a replacement payload at confirmation time.
"""
from __future__ import annotations

from copy import deepcopy
import json
import math
import re
from urllib.parse import quote, urlencode

from app.core.config import get_setting
from app.services import fleet_cache, tesla
from app.services.errors import ServiceError

_SECRET_FIELD = re.compile(r"password|passcode|pin$|secret|private_key|token|authorization|apiclientkey", re.I)
_PRIVATE_FIELD = re.compile(r"(?:^|_)vin$|latitude|longitude|^(?:lat|lon|lng)$", re.I)


def redact(value, *, include_location: bool = True):
    if isinstance(value, dict):
        return {key: "[已隐藏]" if _SECRET_FIELD.search(str(key)) or (
                    include_location and _PRIVATE_FIELD.search(str(key))) else redact(item, include_location=include_location)
                for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item, include_location=include_location) for item in value]
    if isinstance(value, str) and include_location:
        vin = get_setting("TESLA_VIN")
        if vin:
            value = value.replace(vin, "[已隐藏 VIN]")
        if re.search(r"(?:纬度|经度|北纬|南纬|东经|西经|\b(?:lat|lon|lng|latitude|longitude)\b)\s*[:：=]?\s*[+\-\d零一二三四五六七八九十百]|"
                     r"[+\-]?\d{1,2}\.\d+\s*[,，]\s*[+\-]?\d{1,3}\.\d+", value, re.I):
            return "[含精确位置的内容已隐藏]"
    return value


def _catalog():
    from app.services.tesla_fleet_catalog import FLEET_ENDPOINTS
    return FLEET_ENDPOINTS


def _blocked(endpoint: dict) -> bool:
    """User exclusions remain enforced even if catalog exposure is changed."""
    if endpoint.get("enabled") is False or endpoint.get("disabled_reason") or not endpoint.get("user_facing", True):
        return True
    name = endpoint.get("id", "") + " " + endpoint.get("path", "")
    if "erase_user_data" in name:
        return True
    if endpoint.get("category") != "query":
        # Mode activation may establish a new PIN, so those complete endpoints
        # are excluded rather than allowing the model to choose a PIN branch.
        if re.search(r"(?:set|reset|clear)[_a-z]*pin|pin[_a-z]*(?:set|reset|clear)|set_valet_mode|speed_limit_activate|parental_controls_activate", name):
            return True
    return False


def validate(value, schema: dict, path: str = "arguments") -> None:
    """Validate the JSON Schema vocabulary used by the reviewed endpoint catalog."""
    if schema is False:
        raise ServiceError(f"工具参数 {path} 不允许")
    if schema is True or not schema:
        return
    for option in schema.get("allOf", ()):
        validate(value, option, path)
    for keyword in ("anyOf", "oneOf"):
        if keyword in schema:
            count = 0
            for option in schema[keyword]:
                try:
                    validate(value, option, path)
                    count += 1
                except ServiceError:
                    pass
            if count == 0 or (keyword == "oneOf" and count != 1):
                raise ServiceError(f"工具参数 {path} 不符合允许的格式")
    types = schema.get("type")
    types = types if isinstance(types, list) else [types] if types else []
    matches = {
        "object": isinstance(value, dict), "array": isinstance(value, list),
        "string": isinstance(value, str), "boolean": isinstance(value, bool),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "null": value is None,
    }
    if types and not any(matches.get(kind, False) for kind in types):
        raise ServiceError(f"工具参数 {path} 类型错误")
    if "enum" in schema and value not in schema["enum"]:
        raise ServiceError(f"工具参数 {path} 取值不允许")
    if "const" in schema and value != schema["const"]:
        raise ServiceError(f"工具参数 {path} 取值不允许")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value) or not schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf):
            raise ServiceError(f"工具参数 {path} 超出允许范围")
    if isinstance(value, str):
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 100000):
            raise ServiceError(f"工具参数 {path} 长度不允许")
        if schema.get("pattern") and not re.search(schema["pattern"], value):
            raise ServiceError(f"工具参数 {path} 格式错误")
    if isinstance(value, dict):
        if not schema.get("minProperties", 0) <= len(value) <= schema.get("maxProperties", 10000):
            raise ServiceError(f"工具参数 {path} 属性数量超出允许范围")
        properties = schema.get("properties", {})
        if set(schema.get("required", ())) - set(value):
            raise ServiceError(f"工具参数 {path} 缺少必填项")
        additional = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in properties:
                validate(item, properties[key], f"{path}.{key}")
            elif additional is False:
                raise ServiceError(f"工具参数 {path} 包含未定义字段")
            elif isinstance(additional, dict):
                validate(item, additional, f"{path}.{key}")
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 1000):
            raise ServiceError(f"工具参数 {path} 数量超出允许范围")
        if schema.get("uniqueItems") and len({json.dumps(item, sort_keys=True) for item in value}) != len(value):
            raise ServiceError(f"工具参数 {path} 不允许重复项")
        for index, item in enumerate(value):
            validate(item, schema.get("items", {}), f"{path}[{index}]")


def router_category(endpoint: dict) -> str:
    domain = endpoint.get("domain", "vehicle")
    if domain in {"energy", "account", "charging"}:
        return domain
    if domain in {"partner", "admin"} or endpoint["category"] == "admin":
        return "admin"
    return "queries" if endpoint["category"] == "query" else "vehicle"


def category_tools() -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    for endpoint_id, endpoint in _catalog().items():
        if _blocked(endpoint):
            continue
        name = "fleet_" + endpoint_id
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
            raise RuntimeError("Fleet catalog contains an invalid tool name")
        schema = deepcopy(endpoint["parameters"])
        # A configured VIN is injected before validation. Other identifiers must
        # come from the user or a preceding read-only API result.
        schema["required"] = [key for key in schema.get("required", ()) if key != "vin"]
        description = endpoint["description_zh"]
        if endpoint.get("limitations"):
            description += "；限制：" + "；".join(endpoint["limitations"])
        result.setdefault(router_category(endpoint), []).append({
            "type": "function", "function": {"name": name, "description": description,
                                                "parameters": schema},
        })
    # Cross-device operations need documented discovery results before selecting
    # a path identifier. Reuse these read-only tools without exposing mutations.
    discovery = {tool["function"]["name"]: tool for group in result.values() for tool in group}
    for category, name in (("energy", "fleet_energy_products"),
                           ("charging", "fleet_charging_history")):
        tool = discovery.get(name)
        if tool and all(item["function"]["name"] != name for item in result.get(category, ())):
            result.setdefault(category, []).append(deepcopy(tool))
    return result


def is_query_tool(name: str) -> bool:
    endpoint = _catalog().get(name.removeprefix("fleet_")) if name.startswith("fleet_") else None
    return bool(endpoint and endpoint["category"] == "query")


def _prepare(endpoint_id: str, arguments: dict) -> tuple[dict, dict]:
    endpoint = _catalog().get(endpoint_id)
    if not endpoint or _blocked(endpoint):
        raise ServiceError("Tesla 接口不在允许的调用目录中")
    if not isinstance(arguments, dict):
        raise ServiceError("Tesla 接口参数必须是对象")
    if endpoint.get("capability_available") is False:
        raise ServiceError(endpoint.get("unavailable_reason") or "Tesla 官方代理暂不支持此接口")
    args = deepcopy(arguments)
    properties = endpoint["parameters"].get("properties", {})
    if "vin" in properties and not args.get("vin"):
        vin = get_setting("TESLA_VIN")
        if vin:
            args["vin"] = vin
    validate(args, endpoint["parameters"])
    return endpoint, args


async def _execute_validated(endpoint: dict, args: dict) -> dict:
    if _blocked(endpoint):
        raise ServiceError("此 Tesla 接口未启用，删除数据及修改 PIN 的操作不允许调用")
    if endpoint.get("capability_available") is False:
        raise ServiceError(endpoint.get("unavailable_reason") or "Tesla 官方代理暂不支持此接口")
    data = await _request_validated(endpoint, args)
    response = data.get("response", data)
    if endpoint["category"] != "query" and response is False:
        raise ServiceError("Tesla 返回失败结果，未确认操作成功")
    if isinstance(response, dict) and (response.get("error") or response.get("result") is False):
        raise ServiceError("Tesla 拒绝操作：" + str(response.get("reason") or "返回失败结果")[:200])
    if endpoint["category"] == "query":
        if endpoint.get("allow_empty_response") and data.get("empty_response"):
            return {"ok": True, "endpoint": endpoint["id"], "response": None,
                    "data_source": "tesla_api", "empty_response": True,
                    "message": "Tesla 返回空响应，此账户或能源套餐没有可读取的此项数据；不得编造费率或设备数值"}
        if response is None:
            raise ServiceError("Tesla 查询未返回有效数据")
        # Subsequent location tools need the real query coordinates. Audit logs
        # take a separate private-field-redacted copy; wire arguments stay intact.
        result = {"ok": True, "endpoint": endpoint["id"], "response": redact(response, include_location=False), "data_source": "tesla_api"}
        if endpoint.get("token_type") == "charging_client":
            result.update(business_status_unverified=True, message="已收到 Tesla 商业充电接口响应；请按 status_code/status_message 说明业务状态，不得仅凭 HTTP 200 声称查询成功或没有账单")
        if endpoint.get("response_format") == "pdf":
            result["download_url"] = "/api/tesla/documents/download?" + urlencode({
                "endpoint_id": endpoint["id"], "arguments": json.dumps(args, ensure_ascii=False, separators=(",", ":"))})
            result["message"] = "已取得 PDF 账单，请通过本站登录保护的下载链接查看，不要朗读账单二进制内容"
        return result
    rule = endpoint.get("success_rule", "result_true")
    confirmed = isinstance(response, dict) and response.get("result") is True
    expected = endpoint.get("expected_response")
    if expected:
        actual = data
        for component in expected["path"].split("."):
            actual = actual.get(component) if isinstance(actual, dict) else None
        confirmed = actual == expected["equals"] and type(actual) is type(expected["equals"])
        if not confirmed:
            raise ServiceError("Tesla 未确认设置成功：响应缺少文档规定的成功状态")
        return {"ok": True, "endpoint": endpoint["id"], "response": redact(response),
                "accepted": True, "confirmed": True, "message": "Tesla 已确认执行成功"}
    if rule == "result_true" and not confirmed:
        raise ServiceError("Tesla 未确认操作成功：响应缺少 result:true")
    if rule in {"response_code_201", "code_201", "response_code_204"}:
        confirmed = isinstance(response, dict) and response.get("code") == (204 if rule == "response_code_204" else 201)
        if not confirmed:
            raise ServiceError("Tesla 未确认设置成功：响应缺少成功状态码")
    elif rule not in {"result_true", "http_2xx"}:
        raise ServiceError("Tesla 接口未配置可验证的成功规则")
    return {"ok": True, "endpoint": endpoint["id"], "response": redact(response),
            "accepted": True, "confirmed": confirmed,
            "message": "Tesla 已确认执行成功" if confirmed else "Tesla 接口已接受请求；尚未核实设备最终状态，不得声称设备已完成操作"}


async def _request_validated(endpoint: dict, args: dict) -> dict:
    path = endpoint["path"]
    query, body = {}, {}
    locations = endpoint["parameter_locations"]
    for key, value in args.items():
        location = locations.get(key)
        if location == "path":
            if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value):
                raise ServiceError("Tesla 接口路径参数无效")
            path = path.replace("{" + key + "}", quote(str(value), safe=""))
        elif location == "query":
            query[key] = str(value).lower() if isinstance(value, bool) else value
        elif location == "body":
            body[key] = value
        else:
            raise ServiceError("Tesla 接口目录缺少参数位置定义")
    if "{" in path or "}" in path:
        raise ServiceError("Tesla 接口缺少路径参数")
    mutation = endpoint["category"] != "query"
    return await tesla.request_endpoint(endpoint["method"], path,
        body if body or endpoint["method"] in {"POST", "PUT", "PATCH"} else None,
        params=query or None, transport=endpoint["transport"], mutation=mutation,
        token_type=endpoint.get("token_type", "user"), response_format=endpoint.get("response_format", "json"),
        allow_empty_response=endpoint.get("allow_empty_response", False),
        partner_scopes=tuple(endpoint.get("scopes", ())),
        expected_http_status=endpoint.get("expected_http_status"))


async def fetch_document(endpoint_id: str, arguments: dict) -> tuple[bytes, str]:
    """For an authenticated HTTP download route only; bytes never enter Live."""
    endpoint, args = _prepare(endpoint_id, arguments)
    if endpoint.get("response_format") != "pdf" or endpoint["category"] != "query":
        raise ServiceError("此接口不是可下载的只读账单")
    data = await _request_validated(endpoint, args)
    content = data.get("_document_bytes")
    if not isinstance(content, bytes) or not content.startswith(b"%PDF-"):
        raise ServiceError("Tesla 未返回有效的 PDF 账单")
    return content, "tesla-invoice.pdf"


def cache_account():
    return get_setting("TESLA_CLIENT_ID") + "|" + get_setting("TESLA_API_URL", tesla.DEFAULT_API_URL)


def cache_grant():
    return get_setting("TESLA_ACCESS_TOKEN")


async def execute(endpoint_id: str, arguments: dict, *, context_id: str | None = None,
                  request_intent: str | None = None) -> dict:
    endpoint, args = _prepare(endpoint_id, arguments)
    if endpoint_id == "vehicle_wake_up":
        online = await tesla.wake_and_wait()
        if not online:
            return {"ok": False, "error": "已发送唤醒请求，但车辆超过 25 秒仍未上线"}
        return {"ok": True, "endpoint": endpoint_id, "state": "online", "message": "车辆已唤醒在线"}
    # Mixed responses (including current battery estimates) cannot be served
    # from the sales-spec cache. Opt in only for a narrowly worded request.
    static_specs = endpoint_id == "vehicle_specs" and bool(re.fullmatch(
        r"(?:请|帮我|麻烦|重新|刷新|查一下|查|查询|看看|仅|只|只看|这辆车|车辆|我的车|的)*"
        r"(?:静态)?销售规格[。？?]?", (request_intent or "").strip()))
    if (endpoint_id == "vehicle_options" or static_specs) and get_setting("FLEET_CACHE_DSN"):
        grant = cache_grant
        if static_specs:
            scopes = tuple(endpoint["scopes"])
            await tesla._partner_token(scopes=scopes)
            grant = lambda: tesla.current_partner_grant(scopes)
        return await fleet_cache.cached_query(
            endpoint, args, lambda: _execute_validated(endpoint, args),
            grant=grant, account=cache_account, request_intent=request_intent or "",
            static_only=static_specs, refresh=bool(re.search(r"重新|刷新", request_intent or "")))
    return await _execute_validated(endpoint, args)
