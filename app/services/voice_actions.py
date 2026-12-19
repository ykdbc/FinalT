"""Short, explicit Chinese requests. Only read_vehicle may run speculatively."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import math
import re
import time
import unicodedata

from app.core.log_bus import log_bus
from app.core.config import get_setting
from app.services import fleet_cache, tesla, tesla_fleet
from app.services.errors import ServiceError

location_provider = ContextVar("client_location", default=None)
_DIGITS = str.maketrans("零〇一二两三四五六七八九", "001223456789")
_TEMP = r"(\d{1,2}(?:\.\d+)?)"
_ZONE = r"(主驾|副驾)(?:驶)?(?:座位|座|位)?(?:的)?(?:空调)?(?:的)?(?:温度)?"
_SET = r"(?:调(?:整)?|设(?:置|定)?|改|升|降)(?:一下)?(?:到|成|至|为)?"
_CABIN = r"(?:(?:车内|车辆|车里|车上|车子|车厢|车载)(?:的)?)?(?:空调(?:的)?(?:(?:设定|设置|目标)(?:的)?)?(?:温度)?|温度)"
_START = r"(?:打开|开启|启动)(?:车内|车辆|车载)?空调"
_PREFIX = re.compile(r"^(?:请你|请|帮我|麻烦你|麻烦|给我|你帮我|帮忙|再帮我)+")
_HELP = r"(?:(?:给我|帮我|请你|请|麻烦你|麻烦|再|重新))*"
_LEADING = r"(?:(?:把|将)|(?:给我|帮我|请你|请|麻烦你|麻烦|再|重新))*"
_NEGATION = r"不要|别|不许|禁止|不能|不用|不必|不需要|无需|先不|暂不|不想"
_HISTORY = r"刚才|之前|以前|昨天|已经|曾经|刚刚|上次|上回|前天|当时"
_NO_CONTROL = re.compile(_NEGATION + r"|"
                         r"如果|假如|要是|倘若|等到|是否|是不是|能不能|能否|可否|可不可以|"
                         r"怎么|如何|为什么|吗|么|有没有|了吗|了没|[?？]|"
                         + _HISTORY)


def clean(text):
    text = re.sub(r"[\s，,。!！、]", "", unicodedata.normalize("NFKC", text))
    return _PREFIX.sub("", text).replace("摄氏度", "度").replace("℃", "度").replace("°C", "度")


def _numbers(text):
    def convert(m):
        if m[0] == "百" and m.string[m.end():].startswith("分之"):
            return "百"
        if m[0] == "一" and m.string[m.end():].startswith("下"):
            return "一"
        integer, dot, fraction = m[0].partition("点")
        digits = integer.translate(_DIGITS)
        if not any(unit in integer for unit in "十百千"):
            value = digits
        else:
            total, current = 0, 0
            for character in integer:
                if character in "十百千":
                    total += (current or 1) * {"十": 10, "百": 100, "千": 1000}[character]
                    current = 0
                else:
                    current = int(character.translate(_DIGITS))
            value = str(total + current)
        return value + ("." + fraction.translate(_DIGITS) if dot else "")
    text = re.sub(r"[零〇一二两三四五六七八九十百千]+(?:点[零〇一二两三四五六七八九]+)?", convert, text)
    return re.sub(r"(?<=\d)点(?=\d)", ".", text).replace("度半", ".5度")


def _thermal_text(text):
    # Speech fillers are removed only from the closed climate grammar. Never
    # drop negation, question words, time qualifiers, or old/new numeric values.
    return re.sub(r"呃|嗯", "", text)


def read_kind(text):
    """Closed read-only grammar. No write functions or model calls on this path."""
    s = clean(text).rstrip("?？呢呀啊")
    if re.search(r"空调|温度|主驾|副驾", s):
        s = _thermal_text(s)
    history = re.fullmatch(r"(?P<refresh>重新|刷新)?(?:查一下|查询|查下|查|告诉我|看一下|看看)?"
                           r"(?:上次|最近一次)(?:记录|保存)(?:的)?(?:车辆|车机|车载系统|汽车)"
                           r"(?:的)?(?:系统|软件|固件)?版本(?:号)?(?:是什么|是多少|多少)?", s)
    if history:
        return "firmware_refresh" if history["refresh"] else "firmware_record"
    config = re.fullmatch(
        r"(?P<refresh>重新|刷新|更新一下|重新帮我)?(?:查询一下|查询|查一下|查下|查看|看看|看一下|告诉我|我想知道|请问|查)?"
        r"(?:(?:我的|这辆|我这辆)?(?:汽车|车辆|车子|车)的?"
        r"(?:配置|是什么车型|是什么型号的车|是什么车|是什么(?:车漆)?颜色|配的什么轮毂)|"
        r"(?:(?:我的|这辆|我这辆)?(?:汽车|车辆|车子|车)的?)?"
        r"(?:原厂配置|静态配置|轮毂配置|轮毂型号|车型|车漆颜色|车身颜色|"
        r"车型是什么|车漆是什么颜色|轮毂是什么型号|车身是什么颜色))", s)
    if config:
        return "config_refresh" if config["refresh"] else "config"
    s = re.sub(r"^(?:我想知道|告诉我|查一下|查下|查看|查询一下|查询|读取|看一下|看看|查查|查|确认一下|确认|请问|看下)*", "", s)
    s = re.sub(r"^(?:(?:当前|现在|目前|此时|我的|我这辆|这辆|我|实时|的))+", "", s)
    s = re.sub(r"^(?:车辆|车子|车上|汽车|车里|车内|车厢|车)(?:当前|现在|目前|的)*(?=空调|温度|电量|剩余|还剩|充电|电池|位置|续航|胎压|有多少|还有|几度|多少度|在哪里|在哪儿|在哪$)", "", s)
    if re.fullmatch(r"(?:" + _CABIN + r")(?:现在|当前|目前)?"
                    r"(?:(?:设定|设置|目标)(?:的)?(?:温度)?)?(?:的)?(?:是|为)?"
                    r"(?:多少度|几度|多少|是多少度|是几度)", s):
        return "climate"
    if re.fullmatch(r"(?:(?:车内外|车外|车内|车里|车厢|外面|室外|主驾|副驾|空调|车内和车外)(?:的)?(?:空调)?(?:设定|设置|目标)?(?:的)?温度|温度|空调设定温度|车内外)(?:现在|当前|分别|设置|设定|值|情况|是多少度|多少度|是几度|几度|多少|是多少|为多少度|怎么样)*|(?:多少度|几度)|空调(?:状态|开着吗|打开了吗|开启了吗|有没有开|开没开|是否开启|是否打开|是否开着|开了吗)", s):
        return "climate"
    if re.fullmatch(r"(?:车内|车辆|空调|车内空调)?温度(?:设置|设定)?(?:是否|有没有|是不是)(?:已|已经)?(?:调到|设置为|设为)?\d{1,2}(?:\.\d+)?度", _numbers(s)):
        return "climate"
    if re.fullmatch(r"(?:还剩|还剩下|还有|剩余|剩下|有|当前)?(?:电量|电池电量|电池状态|电量和续航|续航里程|续航|多少电|多少电量|百分之多少电|还能跑多远|能跑多远)(?:还剩|还有|剩余|剩下|有|是|为|多少|多少公里|几公里|怎么样|情况|吗|百分之几)*", s):
        return "battery"
    if re.fullmatch(r"充电(?:状态|情况|进度|上限|功率|了吗|还要多久)|正在充电吗|在充电吗", s):
        return "charge"
    if re.fullmatch(r"(?:四个)?(?:轮胎)?胎压(?:状态|情况|正常吗|是多少|多少)?", s):
        return "tires"
    if re.fullmatch(r"(?:车辆|车子|车)?(?:车门|车窗|门窗|门锁|车锁|车门和车窗|车窗和车门|车门锁)(?:状态|情况|关好了吗|都关了吗|锁了吗|锁好了吗|有没有关好|有没有锁好)", s):
        return "body"
    if re.fullmatch(r"(?:车辆|车子|车)?(?:位置|在哪儿|在哪里|在哪|停在哪里|停在哪儿|停在哪)", s):
        return "location"
    return None


def _result(category, executed, error=None, **extra):
    result = dict(ok=not error, category=category, executed=executed, **extra)
    if error:
        result["error"] = error
    return result


async def _read_temperature():
    # Only the read-only voice question may fall back to a dated snapshot.
    # Verification after a write and preserving the other zone always use live data.
    try:
        return await tesla.get_climate_state()
    except tesla.TeslaAPIError as exc:
        if exc.status_code != 408:
            raise
        try:
            state = (await tesla.get_data("vehicle_data_cached")).get("climate_state")
            stamp = state.get("timestamp") if isinstance(state, dict) else None
            if (type(stamp) not in (float, int) or not math.isfinite(stamp)
                    or not 0 < stamp <= (time.time() + 60) * 1000):
                raise exc
            updated = datetime.fromtimestamp(stamp / 1000, timezone(timedelta(hours=8))).isoformat(timespec="seconds")
        except (ServiceError, OverflowError, ValueError, OSError):
            raise exc from None
        return {"climate_state": state, "data_source": "cached", "climate_updated_at": updated,
                "freshness_note": "车辆未响应，只能说明上次记录的温度和时间，无法确认实时状态"}


async def _read_firmware_record(refresh):
    vin = get_setting("TESLA_VIN")
    if not vin:
        raise ServiceError("请先配置 TESLA_VIN")

    async def load():
        raw = (await tesla.get_data("vehicle_data_cached")).get("vehicle_state")
        if isinstance(raw, dict):
            # Exclude the build hash, all other state, and all device identifiers.
            version = str(raw.get("car_version") or "").strip().partition(" ")[0]
            record = fleet_cache.project_firmware(version, raw.get("timestamp"))
            if record:
                return {"ok": True, "endpoint": "vehicle_firmware_record",
                        "response": record, "data_source": "tesla_api"}
        raise ServiceError("Tesla 没有返回带时间的车机版本记录")

    data = await fleet_cache.cached_query(
        {"id": "vehicle_firmware_record", "method": "GET", "category": "query"},
        {"vin": vin}, load, grant=tesla_fleet.cache_grant, account=tesla_fleet.cache_account,
        refresh=refresh)
    recorded = datetime.fromtimestamp(data["response"]["timestamp"] / 1000, timezone(timedelta(hours=8)))
    data["recorded_at"] = recorded.isoformat(timespec="seconds")
    data["message"] = "请按北京时间播报上次记录的车机软件版本和记录时间，无法确认当前版本。"
    return data


async def _read_config(refresh):
    vin = get_setting("TESLA_VIN")
    if not vin:
        raise ServiceError("请先配置 TESLA_VIN")

    async def load():
        # The offline Fleet snapshot doesn't include vehicle_config.
        raw = await tesla.get_data("vehicle_data?endpoints=vehicle_config")
        return {"vehicle_config": raw.get("vehicle_config")}

    result = await fleet_cache.cached_config(
        load, vin=vin, grant=tesla_fleet.cache_grant,
        account=tesla_fleet.cache_account, refresh=refresh)
    if not result.get("ok"):
        raise ServiceError(result.get("error") or "未能读取车辆配置")
    result["freshness_note"] = "仅限静态配置，获取时间代表本站取到资料的时间，不代表实时车况。"
    return result


_WMO_WEATHER = {
    0: "晴朗", 1: "大部晴朗", 2: "多云", 3: "阴天",
    45: "有雾", 48: "冻雾",
    51: "毛毛雨", 53: "小雨", 55: "中雨", 56: "冻毛毛雨", 57: "冻雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "小冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "阵雨", 81: "中阵雨", 82: "大暴雨", 85: "小阵雪", 86: "大阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "强雷暴伴冰雹",
}


def _driving_weather_impact(code: int | None, temp: float | None, wind_kmh: float | None,
                            precip: float | None, visibility_m: float | None) -> str:
    tips = []
    if code in {56, 57, 66, 67, 71, 73, 75, 77, 85, 86}:
        tips.append("雨雪或结冰路面附着力下降，建议柔和控制电门并注意动能回收减速幅度")
    elif code in {51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99} or (precip and precip > 0.2):
        tips.append("路面湿滑，建议降低车速、拉大跟车距离，注意积水打滑")
    if code in {45, 48} or (visibility_m is not None and visibility_m < 2000):
        tips.append("能见度偏低，注意开启雾灯并谨慎变道")
    if wind_kmh is not None and wind_kmh >= 38:
        tips.append("风力较大，高速行车注意横风并稳握方向盘")
    if temp is not None and temp <= 5:
        tips.append("气温偏低，电池续航可能略有衰减且胎压易偏低")
    elif temp is not None and temp >= 35:
        tips.append("气温较高，建议提前开启空调降温")
    return "；".join(tips) if tips else "当前天气平稳，对正常驾驶无明显不利影响"


async def _fetch_local_weather(lat: float, lon: float) -> dict | None:
    import httpx
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "current": "temperature_2m,precipitation,weather_code,wind_speed_10m,visibility",
        "timezone": "Asia/Shanghai",
    }
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(url, params=params)
            if not resp.is_success:
                return None
            cur = (resp.json() or {}).get("current") or {}
    except Exception:
        return None
    code = cur.get("weather_code")
    temp = cur.get("temperature_2m")
    wind = cur.get("wind_speed_10m")
    precip = cur.get("precipitation")
    vis = cur.get("visibility")
    condition = _WMO_WEATHER.get(code, "未知天气") if isinstance(code, int) else "未知天气"
    return {
        "condition": condition,
        "temperature_c": temp,
        "wind_kmh": wind,
        "precipitation_mm": precip,
        "visibility_m": vis,
        "driving_impact": _driving_weather_impact(code, temp, wind, precip, vis),
    }


async def _reverse_geocode(lat: float, lon: float) -> dict | None:
    import httpx
    from app.core.config import get_setting

    ak = get_setting("BAIDU_MAP_AK")
    if not ak:
        return None
    url = "https://api.map.baidu.com/reverse_geocoding/v3/"
    params = {
        "ak": ak,
        "output": "json",
        "coordtype": "wgs84ll",
        "location": f"{round(lat, 6)},{round(lon, 6)}",
        "extensions_poi": "1",
    }
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(url, params=params)
            if not resp.is_success:
                return None
            payload = resp.json() or {}
    except Exception:
        return None
    if payload.get("status") != 0:
        return None
    res = payload.get("result") or {}
    formatted = str(res.get("formatted_address") or "").strip()
    semantic = str(res.get("sematic_description") or "").strip()
    comp = res.get("addressComponent") or {}
    city = str(comp.get("city") or "").strip()
    district = str(comp.get("district") or "").strip()
    address = f"{formatted}（{semantic}）" if formatted and semantic and semantic not in formatted else (formatted or semantic)
    if not address:
        return None
    return {
        "address": address,
        "city": city,
        "district": district,
        "landmark": semantic,
    }


def _collect_vehicle_alerts(vs: dict, cs: dict) -> list[str]:
    alerts = []
    tire_labels = (("fl", "左前"), ("fr", "右前"), ("rl", "左后"), ("rr", "右后"))
    low_tires = []
    for suffix, label in tire_labels:
        pressure = vs.get(f"tpms_pressure_{suffix}")
        warn = vs.get(f"tpms_soft_warning_{suffix}") is True
        if warn or (isinstance(pressure, (int, float)) and 0 < pressure < 2.5):
            low_tires.append(f"{label}({pressure:.2f}bar)" if isinstance(pressure, (int, float)) else label)
    if low_tires:
        alerts.append("胎压偏低告警：" + "、".join(low_tires))
    open_parts = []
    for key, label in (("df", "主驾车门"), ("pf", "副驾车门"), ("dr", "左后车门"), ("pr", "右后车门"),
                       ("ft", "前备箱"), ("rt", "后备箱")):
        if vs.get(key):
            open_parts.append(label)
    if open_parts:
        alerts.append("未关闭：" + "、".join(open_parts))
    open_windows = [label for key, label in (("fd_window", "主驾窗"), ("fp_window", "副驾窗"),
                                             ("rd_window", "左后窗"), ("rp_window", "右后窗")) if vs.get(key)]
    if open_windows:
        alerts.append("车窗未关：" + "、".join(open_windows))
    level = cs.get("battery_level")
    if isinstance(level, (int, float)) and level <= 20:
        alerts.append(f"电量偏低（{level}%）")
    sw = vs.get("software_update")
    if isinstance(sw, dict) and sw.get("status") in {"available", "scheduled", "downloading"}:
        ver = sw.get("version") or ""
        alerts.append(f"车机有可用更新（{ver}）" if ver else "车机有可用系统更新")
    return alerts


async def _read_checkup() -> dict:
    raw = await tesla.get_data("vehicle_data?endpoints=charge_state%3Bclimate_state%3Bvehicle_state%3Bdrive_state%3Blocation_data")
    cs = raw.get("charge_state") or {}
    vs = raw.get("vehicle_state") or {}
    ds = raw.get("drive_state") or {}
    alerts = _collect_vehicle_alerts(vs, cs)
    locked = vs.get("locked")
    shift = ds.get("shift_state")
    parked_or_locked = (locked is True) or (shift in (None, "P"))
    open_doors = [label for key, label in (("df", "主驾门"), ("pf", "副驾门"), ("dr", "左后门"), ("pr", "右后门")) if vs.get(key)]
    open_trunks = [label for key, label in (("ft", "前备箱"), ("rt", "后备箱")) if vs.get(key)]
    open_windows = [label for key, label in (("fd_window", "主驾窗"), ("fp_window", "副驾窗"),
                                             ("rd_window", "左后窗"), ("rp_window", "右后窗")) if vs.get(key)]
    security = {
        "locked": locked,
        "parked_or_locked": parked_or_locked,
        "all_doors_closed": not open_doors,
        "all_trunks_closed": not open_trunks,
        "all_windows_closed": not open_windows,
        "open_items": open_doors + open_trunks + open_windows,
    }
    lat = ds.get("latitude") if isinstance(ds.get("latitude"), (int, float)) else ds.get("native_latitude")
    lon = ds.get("longitude") if isinstance(ds.get("longitude"), (int, float)) else ds.get("native_longitude")
    has_coords = isinstance(lat, (int, float)) and isinstance(lon, (int, float))
    if has_coords:
        weather, place = await asyncio.gather(
            _fetch_local_weather(lat, lon),
            _reverse_geocode(lat, lon),
        )
    else:
        weather, place = None, None
    battery_range = cs.get("battery_range")
    range_km = round(battery_range * 1.60934, 1) if isinstance(battery_range, (int, float)) else None
    charging_state = cs.get("charging_state")
    is_charging = charging_state == "Charging"
    battery = {
        "battery_level": cs.get("battery_level"),
        "battery_range_km": range_km,
        "charging_state": charging_state,
        "is_charging": is_charging,
        "charger_power_kw": cs.get("charger_power") if is_charging else None,
        "charge_limit_soc": cs.get("charge_limit_soc") if is_charging else None,
        "minutes_to_full_charge": cs.get("minutes_to_full_charge") if is_charging else None,
    }
    return {
        "data_source": "live",
        "has_alerts": bool(alerts),
        "alerts": alerts,
        "security": security,
        "location": place,
        "weather": weather,
        "battery": battery,
        "instruction": (
            "有告警项先报告警，无告警项则直接跳过不提；若车辆处于锁车或停放状态，务必明确播报车门、前后备箱和车窗的锁止与关闭状态；"
            "随后简报当前中文位置与实时天气及对驾驶的影响（严禁念出原始经纬度数字）；最后报电量与续航，若正在充电务必播报当前充电状态、功率及预计充满剩余时间。"
        ),
    }


async def read_vehicle(kind, category="queries"):
    start = time.monotonic()
    try:
        if kind == "checkup":
            name = "vehicle_checkup"
            data = await _read_checkup()
        elif kind in ("firmware_record", "firmware_refresh"):
            name = "get_recorded_vehicle_firmware"
            data = await _read_firmware_record(kind == "firmware_refresh")
        elif kind in ("config", "config_refresh"):
            name = "get_vehicle_static_config"
            data = await _read_config(kind == "config_refresh")
        elif kind == "climate":
            reading = await _read_temperature()
            raw = reading["climate_state"]
            keys = ("inside_temp", "outside_temp", "driver_temp_setting", "passenger_temp_setting", "is_climate_on")
            name = "get_vehicle_climate_state"
            data = {"data_source": "live", **reading, "climate_state": {k: raw[k] for k in keys if raw.get(k) is not None}}
            if not data["climate_state"]:
                raise ServiceError("Tesla 没有返回温度或空调开关状态")
        elif kind in ("battery", "location"):
            raw = await tesla.get_location_and_battery()
            name = "get_vehicle_location_and_battery"
            if kind == "location":
                if raw.get("data_source") != "live" or any(raw.get(k) is None for k in ("lat", "lon")):
                    raise ServiceError("车辆未提供实时位置，无法确认当前位置")
                place = await _reverse_geocode(raw["lat"], raw["lon"])
                if place:
                    data = {
                        "data_source": raw["data_source"],
                        **place,
                        "instruction": "直接向车主播报中文地址（address），严禁念出原始经纬度坐标数字。",
                    }
                else:
                    data = {k: raw[k] for k in ("lat", "lon", "data_source")}
            else:
                if raw.get("battery_level") is None and raw.get("battery_range_km") is None:
                    raise ServiceError("Tesla 没有返回电量或续航")
                data = {k: v for k, v in raw.items() if k not in ("lat", "lon")}
        else:
            group, keys = {
                "charge": ("charge_state", "charging_state battery_level charge_limit_soc charger_power minutes_to_full_charge"),
                "tires": ("vehicle_state", "tpms_pressure_fl tpms_pressure_fr tpms_pressure_rl tpms_pressure_rr"),
                "body": ("vehicle_state", "locked df dr pf pr ft rt fd_window fp_window rd_window rp_window"),
            }[kind]
            raw = (await tesla.get_data("vehicle_data?endpoints=" + group)).get(group) or {}
            fields = {k: raw[k] for k in keys.split() if raw.get(k) is not None}
            if not fields:
                raise ServiceError("Tesla 没有返回所需的车辆状态")
            name = "get_" + group
            data = {"data_source": "live", group: fields}
    except ServiceError as exc:
        if tesla.early_read.get() and getattr(exc, "status_code", None) == 401:
            return None
        result = _result(category, [], str(exc))
    else:
        result = _result(category, [dict(command=name, args={}, result=data)])
    ms = round(1000 * (time.monotonic() - start))
    await log_bus.emit("OK" if result["ok"] else "ERR", category.upper(),
                       f"只读 {kind} -> {ms}ms " + (data["data_source"] if result["ok"] else result["error"]))
    return result


_FIXED = {
    r"(?:打开|开启|启动)(?:车内|车辆|车载)?空调": "auto_conditioning_start",
    r"(?:关闭|关掉|关了|停止)(?:车内|车辆|车载)?空调": "auto_conditioning_stop",
    r"(?:锁车|锁上车门|锁好车门|锁定车辆|给车上锁|锁上所有车门)": "door_lock",
    r"(?:解锁|解锁车辆|解锁车门|解锁所有车门)": "door_unlock",
    r"(?:闪灯|闪一下车灯|闪一下灯)": "flash_lights",
    r"(?:鸣笛|鸣一下笛)": "honk_horn",
    r"(?:打开|开启)充电口(?:盖)?": "charge_port_door_open",
    r"(?:关上|关闭)充电口(?:盖)?": "charge_port_door_close",
    r"(?:开启|开始|启动)充电": "charge_start",
    r"(?:关闭|停止|结束)充电": "charge_stop",
    r"(?:播放|切到|切换到)?下一首(?:歌)?": "media_next_track",
    r"(?:播放|切到|切换到)?上一首(?:歌)?": "media_prev_track",
    r"音量(?:调高|加大)一(?:点|格)": "media_volume_up",
    r"音量(?:调低|减小)一(?:点|格)": "media_volume_down",
}
_WINDOW_VENT = r"(?:让|把|开启|打开)?(?:(?:所有|全部|四个|四扇|四|4个|4扇)(?:的)?)?车?窗(?:户)?(?:全部|都|一起|开启|打开)?通风"
_WINDOW_CLOSE = r"(?:(?:关|关上|关好|关闭)(?:所有|全部|四个|四扇|四|4个|4扇)(?:的)?车?窗(?:户)?|(?:把)?(?:所有|全部|四个|四扇|四|4个|4扇)?车?窗(?:户)?(?:全部|都|一起)(?:关上|关好|关闭))"


def window_action(text):
    s = clean(text)
    if re.fullmatch(_WINDOW_VENT, s):
        return "vent"
    if re.fullmatch(_WINDOW_CLOSE, s):
        return "close"
    return None


def _temp(n):
    value = float(n)
    if not 15 <= value <= 28 or value * 2 % 1:
        raise ServiceError("请指定 15 到 28 度之间的目标温度，精确到半度")
    return value


def parse_control(text):
    """Full matches only. A single-zone request never defaults the other zone."""
    s = clean(text)
    if _NO_CONTROL.search(s):
        return None
    for pattern, command in _FIXED.items():
        if re.fullmatch(pattern, s):
            return [(command, {})]
    action = window_action(text)
    if action:
        return [("window_control", {"command": action})]
    m = re.fullmatch(r"(打开|开启|关闭|关掉)(哨兵模式|方向盘加热|最大除霜)", s)
    if m:
        cmd = {"哨兵模式":"set_sentry_mode", "方向盘加热":"remote_steering_wheel_heater_request",
               "最大除霜":"set_preconditioning_max"}[m[2]]
        return [(cmd, {"on": m[1] in ("开启", "打开")})]
    m = re.fullmatch(r"打开(前备箱|前行李箱|后备箱|后行李箱)", s)
    if m:
        return [("actuate_trunk", {"which_trunk": "front" if m[1].startswith("前") else "rear"})]
    s = _numbers(_thermal_text(s))
    m = re.fullmatch(r"(?:把)?充电上限" + _SET + r"(?:百分之)?(\d{1,3})%?", s)
    if m:
        if not 50 <= int(m[1]) <= 100:
            raise ServiceError("充电上限必须在 50% 到 100% 之间")
        return [("set_charge_limit", {"percent": int(m[1])})]
    m = re.fullmatch(r"(?:把)?(主驾|副驾)(?:驶)?(?:的)?座椅加热(?:调到|设为|开到|调成)([0-3])[档挡]", s)
    if m:
        return [("remote_seat_heater_request", {"seat_position": int(m[1] == "副驾"), "level": int(m[2])})]
    start = re.match(_START + r"(?:并且|然后|并|再|同时|和)?", s)
    tail = s[start.end():] if start else s
    zone = _LEADING + _ZONE + _HELP + r"(?:" + _SET + r")?" + _TEMP + "度?"
    m = re.fullmatch(zone + r"(?:(?:和|并且|并|再)?" + zone + r")?(?:吧|谢谢|就行|就可以)?", tail)
    plan = [("auto_conditioning_start", {})] if start else []
    if m:
        if m[1] == m[3]:
            raise ServiceError("同一侧出现两个目标温度，请分别说明主驾和副驾")
        names = {"主驾": "driver_temp", "副驾": "passenger_temp"}
        args = {names[m[1]]: _temp(m[2])}
        if m[3]:
            args[names[m[3]]] = _temp(m[4])
    else:
        subject = r"(?:" + _CABIN + r")" + ("?" if start else "")
        # The previous reading is deliberately non-capturing. The named target
        # remains 23 in '车内空调21.5度，设置成23度'. A domain subject is
        # required unless this same utterance explicitly starts the A/C first.
        old = r"(?:(?:现在|当前|目前|原来|原本|设定|设置)?(?:的)?(?:是|为)?(?:从)?\d{1,2}(?:\.\d+)?度?)?"
        m = re.fullmatch(_LEADING + r"(?:现在|当前|目前)?(?:设置|调整)?" + subject +
                         old + _HELP + r"(?:" + _SET + r"|到|至|为)(?P<target>\d{1,2}(?:\.\d+)?)度?"
                         r"(?:吧|谢谢|就行|就可以)?", tail)
        if not m:
            return None
        args = dict(driver_temp=_temp(m["target"]), passenger_temp=_temp(m["target"]))
    return plan + [("set_temps", args)]


_MODEL_ZONE = re.compile(r"主驾驶?|驾驶员(?:侧)?|驾驶侧|副驾驶?|乘客侧")
_MODEL_TARGET = re.compile(
    r"(?:(?<!空)调(?:整|高|低)?|设(?:置|定)?|改|升(?:高)?|降(?:低)?|提高|降低|保持|变成|弄到|换成|暖到|热到|冷到|凉到|开到)"
    r"(?P<bridge>[^\d-]{0,28}?)(?P<value>-?\d+(?:\.\d+)?)")
_MODEL_PRESERVE = re.compile(r"(?:" + _MODEL_ZONE.pattern + r")(?:的)?(?:空调)?(?:的)?(?:温度)?"
                             r"(?:保持)?(?:不变|不动|不用改|不要改|别动|无需修改|维持原样)(?!\d)")
_POLITE_REQUEST = re.compile(
    r"^(?:(?:请问|麻烦你|麻烦|请)[\s，,]*)?(?:你|您)?"
    r"(?:能不能|可不可以|能否|可否|可以|能)[\s，,]*(?:请你)?[\s，,]*(?:帮我|替我|给我)")


def unwrap_request(intent):
    """Unwrap an explicit request for assistance, retaining factual questions."""
    source = unicodedata.normalize("NFKC", intent).strip()
    polite = _POLITE_REQUEST.match(source)
    if polite:
        source = source[polite.end():]
        return re.sub(r"(?<!了)吗?[?？]+$|(?<!了)吗$", "", source)
    if re.match(r"^(?:(?:请|麻烦你|麻烦))?(?:帮我|替我|给我)", source):
        return re.sub(r"(?:可以吗|行吗|好吗|好不好)[?？]*$", "", source)
    return source


_POWER_ON_ACTION = r"(?:打开|开启|启动|开)(?:一下)?(?:车内|车辆|车载)?空调"
_POWER_ON = re.compile(_POWER_ON_ACTION + r"|空调.{0,8}(?:打开|开启|启动|开起来)")
_NO_POWER_ON = re.compile(r"(?:" + _NEGATION + r")" + _POWER_ON_ACTION)
_WANTED = re.compile(r"我想|我希望|想要|需要|就行|就可以|让.{0,8}(?:暖|热|凉|冷)")


def _model_temperature_text(intent, *, contextual=False, start_ac=False):
    if not isinstance(intent, str) or not intent.strip():
        raise ServiceError("没有可核实的温控原话，未执行操作")
    source = unwrap_request(intent)
    clauses = [_numbers(_thermal_text(clean(s))) for s in re.split(r"[,。;；]", source) if s.strip()]
    # Scope only *independent* clauses. Keep their subject and numbers for
    # verification. A veto on power can never authorize a power-on operation.
    if len(clauses) > 1:
        for i, clause in enumerate(clauses):
            if not start_ac and _NO_POWER_ON.fullmatch(clause):
                clauses[i] = "空调"
            elif (not start_ac and i == 0 and re.search(r"\d度$", clause)
                  and not _MODEL_ZONE.search(clause) and not _MODEL_TARGET.search(clause)
                  and _MODEL_TARGET.search(clauses[-1])):
                clauses[i] = re.sub(_HISTORY, "", clause)
    text = "".join(clauses)
    if contextual:
        text = re.sub(r"^(?:那么|那就|那)", "", text)
    text = _MODEL_PRESERVE.sub("", text)
    # '分别' is not a negation. A capability/status question without an explicit
    # '帮我/替我' request is still a read, not permission to mutate the vehicle.
    guard = text.replace("分别", "")
    if (_NO_CONTROL.search(guard) or re.search(r"查询|查一下|查看|读取|告诉我|解释|想知道|想问|问问|多少|几度|状态|设定的是|设置的是", guard)
            or re.match(r"^(?:原来|原先|原本)(?:车内|车厢|空调|温度|主驾|副驾)", guard)):
        raise ServiceError("原话是提问、否定、条件或历史描述，未授权本次温控修改")
    if re.search(r"烤箱|冰箱|冰柜|热水器|家里|房间|卧室|客厅|水温", text):
        raise ServiceError("此温度请求不明确属于车辆空调，不能使用车控工具")
    return text


def _model_target_value(segment, *, shorthand=False):
    matches = [match for match in _MODEL_TARGET.finditer(segment)
               if not re.match(r"(?:的)?是", match["bridge"])]
    if matches:
        # The final requested setting wins over a preceding current reading.
        return _temp(matches[-1]["value"])
    concise_zone = shorthand and re.fullmatch(_HELP + r"(?:座位|座|位|的|空调|温度)*-?\d+(?:\.\d+)?度(?:吧|就行|就好|就可以)?", segment)
    if concise_zone or _WANTED.search(segment):
        values = re.findall(r"(-?\d+(?:\.\d+)?)度", segment)
        if values:
            return _temp(values[-1])
    raise ServiceError("无法从本次原话核实明确的目标温度，不能让模型猜测温度")


def build_temperature_plan(*, driver_temp=None, passenger_temp=None, start_ac=False):
    """Build a climate plan from AI-structured arguments using physical bounds only."""
    if type(start_ac) is not bool:
        raise ServiceError("温控计划的开机标志无效")
    supplied = {key: value for key, value in (("driver_temp", driver_temp), ("passenger_temp", passenger_temp)) if value is not None}
    for key, value in supplied.items():
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ServiceError("模型温度参数必须是有限数值")
        supplied[key] = _temp(value)
    plan = [("auto_conditioning_start", {})] if start_ac else []
    if supplied:
        return plan + [("set_temps", supplied)]
    if start_ac:
        return plan
    raise ServiceError("模型没有提供目标温度，未执行操作")


def model_temperature_plan(intent, *, driver_temp=None, passenger_temp=None, start_ac=False, contextual=False):
    """Validate the model's chosen fields without requiring a shortcut template.

    Only model-supplied, explicitly requested zones enter the plan. The executor
    reads the other zone's real setting when the Fleet API needs both values.
    ``contextual`` must come from trusted recent climate context, not the model.
    """
    if type(start_ac) is not bool or type(contextual) is not bool:
        raise ServiceError("温控计划的开机或上下文标志无效")
    text = _model_temperature_text(intent, contextual=contextual, start_ac=start_ac)
    if not (_MODEL_TARGET.search(text) or _WANTED.search(text)) and re.search(r"现在|当前|目前|显示", text):
        raise ServiceError("原话只描述当前温度，没有授权改变设定")
    zones = list(_MODEL_ZONE.finditer(text))
    has_domain = bool(re.search(r"空调|温度|车内|车厢", text) or zones or "主副驾" in text)
    if not has_domain and not contextual:
        raise ServiceError("原话缺少车辆温控对象，不能猜测省略句的操作领域")
    explicit_start = bool(_POWER_ON.search(text))
    if start_ac and not explicit_start:
        raise ServiceError("原话未要求打开空调，模型不得自动增加开机动作")
    if explicit_start and not start_ac:
        raise ServiceError("原话要求开机，但模型计划未包含此动作，未执行不完整计划")
    if re.search(r"(?:关闭|关掉|停止).{0,5}空调|空调.{0,5}(?:关闭|关掉|停止)", text):
        raise ServiceError("此温控计划不能代替关闭空调指令，未自动增加或忽略其他动作")
    supplied = {key: value for key, value in (("driver_temp", driver_temp), ("passenger_temp", passenger_temp)) if value is not None}
    for key, value in supplied.items():
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ServiceError("模型温度参数必须是有限数值")
        supplied[key] = _temp(value)
    if not supplied:
        if start_ac and not re.search(r"\d+(?:\.\d+)?度|调|设置|设定|升|降", text.replace("空调", "")):
            return [("auto_conditioning_start", {})]
        raise ServiceError("模型没有提供用户要求的目标温度，未执行不完整计划")
    shared = bool(re.search(r"主副驾|两侧|两边|主驾驶?(?:和|与|跟)?副驾驶?|副驾驶?(?:和|与|跟)?主驾驶?", text))
    if shared or not zones:
        if shared and "分别" in text:
            values = re.findall(r"-?\d+(?:\.\d+)?", text.split("分别", 1)[1])
            order = (["driver_temp", "passenger_temp"] if "主副驾" in text else
                     ["passenger_temp" if re.match(r"副驾|乘客", zone[0]) else "driver_temp" for zone in zones])
            if len(values) != 2 or len(order) != 2 or len(set(order)) != 2:
                raise ServiceError("分别设置的两个目标缺少明确主副驾顺序，未执行操作")
            expected = {key: _temp(value) for key, value in zip(order, values)}
        else:
            target = _model_target_value(text)
            expected = {"driver_temp": target, "passenger_temp": target}
    else:
        expected = {}
        for index, zone in enumerate(zones):
            key = "passenger_temp" if re.match(r"副驾|乘客", zone[0]) else "driver_temp"
            segment = text[zone.end():zones[index + 1].start() if index + 1 < len(zones) else len(text)]
            target = _model_target_value(segment, shorthand=True)
            if key in expected:
                raise ServiceError("同一区域出现多个设置要求，请明确最终主副驾目标")
            expected[key] = target
    if set(supplied) != set(expected):
        raise ServiceError("模型计划的主副驾区域与原话不一致，不能扩大或漏掉用户要求的区域")
    if any(supplied[key] != expected[key] for key in expected):
        raise ServiceError("模型提供的温度与原话目标不一致，未发送温控操作")
    plan = [("auto_conditioning_start", {})] if start_ac else []
    return plan + [("set_temps", supplied)]


def _safe_args(args):
    return tesla_fleet.redact({k: v for k, v in args.items() if k not in ("lat", "lon", "vin")})


async def _prepare(plan):
    for command, args in plan:
        if command == "set_temps" and len(args) == 1:
            missing = "passenger_temp" if "driver_temp" in args else "driver_temp"
            other = (await tesla.get_climate_state())["climate_state"].get(missing + "_setting")
            if type(other) not in (float, int) or not 15 <= other <= 28:
                raise ServiceError("无法确认另一侧的设定温度，已保留原设置，请明确说出两侧目标温度")
            args[missing] = other
        if command == "window_control" and args["command"] == "close":
            provider = location_provider.get()
            point = await provider() if provider else None
            if not point or not all(type(point.get(k)) in (float, int) and math.isfinite(point[k])
                                    and abs(point[k]) <= limit for k, limit in (("lat", 90), ("lon", 180))):
                raise ServiceError("关闭全部车窗需要用户当前位置，未取得设备定位，未发送关窗命令")
            args.update(lat=point["lat"], lon=point["lon"])


async def _verify_settings(args, *, start_requested=False):
    try:
        state = (await asyncio.wait_for(tesla.get_climate_state(), timeout=3.2))["climate_state"]
    except (ServiceError, asyncio.TimeoutError, KeyError, TypeError):
        state = {}
    values = {k: state.get(k + "_setting") for k in args}
    verified = all(type(values[k]) in (int, float) and abs(values[k] - v) < 0.05 for k, v in args.items())
    on = state.get("is_climate_on")
    on = on if type(on) is bool else None
    message = ("已读回并核对空调设定温度" if verified else
               "Tesla 已回执，但尚未读到一致的设定温度，请勿声称已调好或重复下发")
    if on is False:
        message += ("；空调当前仍未启动，尚未确认开启成功，不会重复下发" if start_requested else
                    "；空调当前未启动，本次只设置温度，没有主动开机")
    elif on is True and verified:
        message += "，空调当前已启动，车内实际气温会逐渐变化"
    return {"state_verified": verified, "settings_readback": values,
            "is_climate_on": on, "message": message}


async def execute_plan(category, intent, plan, context_id=None):
    """Execute an already-authorized model or shortcut plan once, in order.

    This never invents actions. A single-zone setting is completed only with a
    read of the untouched zone's current setting; a failed read prevents writes.
    The caller owns semantic validation; model_temperature_plan supplies it for
    model-selected temperature operations. Fleet validation remains mandatory.
    """
    executed = []
    start = time.monotonic()
    try:
        if category in {"queries", "account"}:
            raise ServiceError("只读分类不能执行控制计划")
        if not isinstance(plan, (list, tuple)) or not plan or any(
                not isinstance(item, (list, tuple)) or len(item) != 2 or not isinstance(item[0], str)
                or not isinstance(item[1], dict) for item in plan):
            raise ServiceError("控制计划格式无效或为空")
        plan = deepcopy(plan)
        if len({command for command, _ in plan}) != len(plan):
            raise ServiceError("控制计划包含重复动作，未发送操作")
        await log_bus.emit("TOOL", "ROUTER", f"计划 [{category}] {tesla_fleet.redact(clean(intent))}")
        await _prepare(plan)
        for command, args in plan:
            res = await tesla_fleet.execute("vehicle_" + command, args, context_id=context_id, request_intent=intent)
            executed.append(dict(command="fleet_vehicle_" + command, args=_safe_args(args), result=res))
            if res.get("confirmation_required"):
                result = dict(ok=False, category=category, executed=executed, confirmation_required=True,
                              message=res.get("message") or res.get("error"))
                break
            if not res.get("ok"):
                raise ServiceError(res.get("error") or "Tesla 未确认操作")
            result = _result(category, executed)
            if command == "set_temps":
                result.update(await _verify_settings(args,
                    start_requested=any(name == "auto_conditioning_start" for name, _ in plan)))
    except ServiceError as exc:
        result = _result(category, executed, str(exc))
    ms = round(1000 * (time.monotonic() - start))
    status = "待确认" if result.get("confirmation_required") else result.get("message") or result.get("error") or "已回执"
    actions = " ".join(str(item["command"]) + str(item["args"]) for item in executed)
    await log_bus.emit("TOOL" if result.get("confirmation_required") else "OK" if result["ok"] else "ERR",
                       category.upper(), f"{actions} -> {ms}ms {status}")
    return result


async def route_direct(category, intent, context_id=None):
    if category in {"home", "energy", "admin"}:
        return None
    kind = read_kind(intent)
    if kind:
        return await read_vehicle(kind, category)
    if "订阅" in intent and not re.search("可用|可购买|可订阅|可选|符合|资格|能够订阅", intent):
        return _result(category, [], "订单、账户信息和可选订阅列表无法证明当前订阅权益，请在 Tesla App 的升级页面核实")
    if re.search("电池健康|电池衰减|电池寿命", intent):
        return _result(category, [], "当前电量和表显续航不能证明电池健康度，无法通过这次查询核实衰减")
    if category in {"queries", "account"}:
        return None
    executed = []
    start = time.monotonic()
    try:
        plan = parse_control(intent)
        if not plan:
            if re.search(r"窗|window", intent, re.I) and re.search(r"打开|关闭|降下|升起|通风|半开|开一半|open|close|vent", intent, re.I) and not re.search("是否|状态|了吗|有没有|查询", intent):
                raise ServiceError("车辆接口仅支持四窗通风或全部关闭，不能控制单窗、单侧或指定开度，未发送命令")
            if re.search(r"(?:打开|推开|开启|拉开).{0,10}(?:车门|侧门|左前门|右前门|左后门|右后门)", intent):
                raise ServiceError("车辆接口不能推开指定车门，未执行整车解锁")
            return None
        return await execute_plan(category, intent, plan, context_id)
    except ServiceError as exc:
        result = _result(category, executed, str(exc))
    ms = round(1000 * (time.monotonic() - start))
    status = "待确认" if result.get("confirmation_required") else result.get("message") or result.get("error") or "已回执"
    actions = " ".join(str(item["command"]) + str(item["args"]) for item in executed)
    if not actions and "plan" in locals() and plan:
        actions = plan[0][0]
    await log_bus.emit("TOOL" if result.get("confirmation_required") else "OK" if result["ok"] else "ERR",
                       category.upper(), f"{actions} -> {ms}ms {status}")
    return result
