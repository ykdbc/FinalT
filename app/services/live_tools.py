"""Tools selected directly by Live's delegated model. No model-supplied URLs or VINs."""
from __future__ import annotations

from app.services.router_engine import CATEGORY_SCHEMAS, ROUTER_TOOLS as LEGACY, _validate
from app.services.errors import ServiceError


def _tool(name, description, properties, required=()):
    return dict(type="function", name=name, description=description, strict=False,
                parameters=dict(type="object", properties=properties, required=list(required),
                                additionalProperties=False))


_TEMP = dict(type="number", minimum=15, maximum=28)
READ_KINDS = ("checkup", "climate", "battery", "charge", "tires", "location", "body", "config",
              "config_refresh", "firmware_record", "firmware_refresh")
_INITIALS = dict(type="string", description="口述的末级地名首字母")
_REGION = dict(type="string", description="对话指定的终点省市区县，不填起点或乡镇")
CORE = [
    _tool("end_conversation", "只用于明确结束交谈。感谢、插话、取消操作、停播、引用、假设、否定或仍有请求时禁用。", {}),
    _tool("search_web", "仅查公开资料，不查私人车辆或账户。",
          {"query": dict(type="string", description="补全上下文的独立公开检索词")}, ["query"]),
    _tool("read_vehicle", "只查本车，优先于queries_router。checkup用于“检查车辆/车况体检/查看车机或车辆状态”（一次并发查告警、门窗锁止、当前定位天气与驾驶影响、电量续航与充电状态）；climate含实温、设温和开关，battery含续航，body含门窗，tires含胎压，config含车型颜色，"
          "firmware_record查历史版本。仅明确要求刷新才用refresh。",
          {"kind": dict(type="string", enum=list(READ_KINDS))}, ["kind"]),
    _tool("set_cabin_temperature", "仅调温不开机，不用先查。只填最终摄氏度，指定单侧只填该侧，否则两侧同值。",
          {"driver_temp": dict(_TEMP, description="主驾"), "passenger_temp": dict(_TEMP, description="副驾")}),
    _tool("start_and_set_cabin_temperature", "仅明确要求开空调并调温时使用，填最终摄氏度。",
          {"driver_temp": dict(_TEMP, description="主驾"), "passenger_temp": dict(_TEMP, description="副驾")}),
    _tool("plan_trip", "一次规划终点和全部途经需求，按语义判断顺序。无途经点时stops填[]。规划或导航默认send为真，预览、假设或不发时为假。",
          {"destination": {"type":"string","description":"终点地名或品牌，城市另填"},
           "region": _REGION, "initials": _INITIALS,
           "stops": {"type":"array","minItems":0,"maxItems":3,"items":{
               "type":"object","additionalProperties":False,"required":["query","position"],"properties":{
                   "query":{"type":"string","description":"当地通用店名或类型，保留品牌，不填商品或猜分店"},
                   "position":{"type":"string","enum":["early","along","late"],
                               "description":"按指定路段，否则出发就近或买来路上用选early，途中along，临近终点late"},
                   "prefer_early":{"type":"boolean","description":"仅推断就近、允许沿路补搜时为真，明确指定时为假"},
                   "region":{"type":"string","description":"仅该站明确指定的城市"}}}},
           "flexible_order":{"type":"boolean","description":"仅并列途经点无顺序要求或依赖时为真，终点始终最后"},
           "preferences":{"type":"string","description":"时间、绕行、店型和顺序等偏好"},
           "send":{"type":"boolean"}}, ["destination","send"]),
    _tool("last_navigation", "查上次选点或回执用status，只读。仅新一轮明确要求重发同一路线时用resend一次。更正、提问或否定不重发。",
          {"action": dict(type="string", enum=["status", "resend"])}, ["action"]),
    _tool("send_planned_trip", "仅当之前已生成未发送的行程草稿时确认发送；若是聊天或联网刚找出的地点（无行程草稿），请直接调用navigate_place(mode=navigate)。若误用本工具，可附带destination和region作为兜底。",
          {"destination": {"type": "string", "description": "可选兜底目的地名称"}, "region": _REGION}),
    _tool("navigate_place", "新单点导航或改目的地。要去、规划或发送用navigate，自动选店。仅搜索或预览用search，明确去最近一家用nearest加地点名，按用户指定序号导航用select。查回执、重发原路线用last_navigation。",
          {"mode": dict(type="string", enum=["search", "navigate", "nearest", "select"]),
           "query": {"type":"string","description":"完整地名或店名，含乡镇、村和楼号，省市区县另填"},
           "region": _REGION, "initials": _INITIALS,
           "locality": dict(type="boolean", description="村镇、社区、道路、山湖等地名填true"),
           "radius_m": dict(type="integer", minimum=1, maximum=50000, description="仅明确限定时填米数"),
           "index": dict(type="integer", minimum=1, maximum=5, description="select时的序号")}, ["mode"]),
    _tool("remember_preference", "跨会话记住车主的常用地点别名（如家、公司、常去充电站）或固定用车习惯（如默认空调温度、座椅加热档位、导航偏好）。",
          {"category": dict(type="string", enum=["place", "habit"]),
           "key": dict(type="string", description="简短名称，如家、公司、空调、座椅加热"),
           "value": dict(type="string", description="具体地址、店名或习惯内容")}, ["category", "key", "value"]),
    _tool("forget_preference", "删除一条已记住的常用地点别名或用车习惯。",
          {"category": dict(type="string", enum=["place", "habit"]),
           "key": dict(type="string", description="要删除的地点别名或习惯名称")}, ["category", "key"]),
]

# Reuse the existing parameter contracts for frequent controls. Richer Fleet
# operations still use the domain planner with the complete catalog for that domain.
CONTROLS = {}
for _domain in ("climate", "body", "charging", "media"):
    for _entry in CATEGORY_SCHEMAS[_domain]:
        _fn = _entry["function"]
        if _fn["name"].startswith("fleet_") or _fn["name"] in {"get_vehicle_climate_state", "set_temps"}:
            continue
        CONTROLS[_fn["name"]] = _domain
        CORE.append({"type": "function", "strict": False, **_fn})

DIRECT = {tool["name"]: tool["parameters"] for tool in CORE}
_FALLBACK = {
    "queries_router": "仅查read_vehicle未涵盖的保修、软件升级资格或配对信息；查车机状态、车况、电量、门窗、胎压、温度一律用read_vehicle，禁止用queries_router。",
    "vehicle_router": "高级车控，如充电计划、定时出发、软件更新",
    "navigation_router": "仅用于用户亲口报出的经纬度",
    "body_router": "高级车身控制，如车窗通风/关闭、遮阳帘、后备箱、HomeLink等",
    "charging_router": "仅查充电账单、发票和商业充电历史",
}


def _wire_tool(tool):
    # Optional properties need no empty required list. The backend prompt
    # explains intent once for all routers. Leave shared validators untouched.
    schema = tool["parameters"]
    if schema.get("required") == []:
        schema = {k: v for k, v in schema.items() if k != "required"}
    props = schema["properties"]
    if "intent" in props:
        intent = {k: v for k, v in props["intent"].items() if k != "description"}
        schema = {**schema, "properties": {**props, "intent": intent}}
    return {**tool, "description": _FALLBACK.get(tool["name"], tool["description"]), "parameters": schema}


ROUTER_TOOLS = [_wire_tool(tool) for tool in CORE] + [
    _wire_tool(tool)
    for tool in LEGACY if tool["name"] not in {"climate_router", "media_router"}
]


def validate_args(name, args):
    schema = DIRECT.get(name)
    if not schema:
        raise ServiceError("未开放该语音工具")
    _validate(args, schema)
