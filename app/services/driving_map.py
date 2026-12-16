"""Baidu driving geometry and ETA, without vehicle commands or location logs.

Inputs and returned path points are (latitude, longitude), GCJ-02 degrees.
The provider path is ``longitude,latitude;...`` and is parsed, never projected,
scaled, guessed, or replaced by a straight origin/destination line.

Official contracts (checked 2026-12-13):
https://lbsyun.baidu.com/docs/webapi?title=directionlite/guide/webservice-lwrouteplanapi/dirve
https://lbsyun.baidu.com/docs/webapi?title=directionv2/webservice-direction/dirve
https://lbsyun.baidu.com/docs/webapi?title=bvr/cruisebrv/api (steps.path order)

Up to ten ordered via points: Lite first, then the standard service on failure.
Eleven to eighteen points: standard only. Returns its first recommended route.
Route comparisons should use the same provider, as provider policies can differ.
Every failure raises a sanitized ServiceError; no credentials/positions are logged.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
import logging
import math

import httpx

from app.core.config import get_setting
from app.services.errors import ServiceError

LITE_URL = "https://api.map.baidu.com/directionlite/v1/driving"
STANDARD_URL = "https://api.map.baidu.com/direction/v2/driving"
REQUEST_DEADLINE_S = 8.0
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_PATH_POINTS = 200000
MAX_ENDPOINT_OFFSET_M = 5000
MAX_WAYPOINT_OFFSET_M = 500

_private_request = ContextVar("driving_map_private_request", default=False)


class _PrivateNetworkLogs(logging.Filter):
    def filter(self, record):
        # httpx INFO normally logs the full query URL (including AK and points).
        # Scope suppression to this async task; other requests retain their logs.
        return not _private_request.get()


_privacy_filter = _PrivateNetworkLogs()
for _name in ("httpx", "httpcore", "httpcore.connection", "httpcore.connection_pool",
              "httpcore.http11", "httpcore.http2", "httpcore.proxy", "httpcore.socks"):
    logging.getLogger(_name).addFilter(_privacy_filter)


def _finite_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _point(value, label):
    if not isinstance(value, (tuple, list)) or len(value) != 2 or not all(
            _finite_number(number) for number in value):
        raise ServiceError(f"{label}必须为有效的 (lat, lon) 经纬度")
    lat, lon = value
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ServiceError(f"{label}经纬度超出范围，不能使用投影坐标")
    return float(lat), float(lon)


def _format_point(point):
    return f"{point[0]:.6f},{point[1]:.6f}"


def _metric(value, label):
    if not _finite_number(value) or not 0 <= value <= 1000000000:
        raise ServiceError(f"百度驾车规划没有返回有效的{label}")
    return math.ceil(value)


def _distance(left, right):
    lat1, lon1, lat2, lon2 = map(math.radians, (*left, *right))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12742000 * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def _verify_via(route, path, waypoints):
    if not waypoints:
        return
    legs = [step.get("leg_index") for step in route["steps"] if isinstance(step, dict) and step.get("path")]
    if any(type(index) is int for index in legs):
        if (not all(type(index) is int for index in legs) or legs != sorted(legs)
                or set(legs) != set(range(len(waypoints) + 1))):
            raise ServiceError("百度返回的途经路段缺失或顺序不一致")
    # Check passage order against actual road geometry as well. Coordinates can
    # snap to a nearby navigable entrance, so allow at most a 500m offset.
    progress = 0.0
    for lat, lon in waypoints:
        scale_x = 111195 * math.cos(math.radians(lat))
        found = False
        for index in range(int(progress), len(path) - 1):
            left, right = path[index:index + 2]
            ax, ay = (left[1] - lon) * scale_x, (left[0] - lat) * 111195
            dx, dy = (right[1] - left[1]) * scale_x, (right[0] - left[0]) * 111195
            length_squared = dx * dx + dy * dy
            t = -(ax * dx + ay * dy) / length_squared if length_squared else 0.0
            minimum = max(0.0, progress - index)
            t = min(1.0, max(minimum, t))
            if (ax + t * dx) ** 2 + (ay + t * dy) ** 2 <= MAX_WAYPOINT_OFFSET_M ** 2:
                progress = index + t
                found = True
                break
        if not found:
            raise ServiceError("百度返回路径没有按顺序经过指定途经点，不能用于绕行比较")


def _path(route, origin, destination, waypoints):
    steps = route.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ServiceError("百度驾车规划缺少真实路线分段，不能猜测沿途路径")
    result = []
    for step in steps:
        if not isinstance(step, dict):
            raise ServiceError("百度驾车规划返回无效路线分段")
        encoded = step.get("path")
        if not isinstance(encoded, str) or not encoded.strip():
            if type(step.get("distance")) in (int, float) and step["distance"] == 0:
                continue  # A zero-distance maneuver adds no geometry.
            raise ServiceError("百度驾车规划缺少真实路径坐标")
        if len(encoded) > MAX_RESPONSE_BYTES:
            raise ServiceError("百度驾车规划路径过大，无法安全处理")
        for item in encoded.split(";"):
            if not item.strip():
                continue
            pair = item.split(",")
            if len(pair) != 2:
                raise ServiceError("百度驾车规划路径编码无效，不能猜测坐标")
            try:
                # Provider strings are longitude,latitude; public contract is lat,lon.
                point = _point((float(pair[1]), float(pair[0])), "路线点")
            except (ValueError, OverflowError):
                raise ServiceError("百度驾车规划路径编码无效") from None
            if not result or result[-1] != point:
                result.append(point)
            if len(result) > MAX_PATH_POINTS:
                raise ServiceError("百度驾车规划路径点过多，无法安全处理")
    if len(result) < 2:
        raise ServiceError("百度驾车规划没有返回完整的真实道路路径")
    if (_distance(result[0], origin) > MAX_ENDPOINT_OFFSET_M
            or _distance(result[-1], destination) > MAX_ENDPOINT_OFFSET_M):
        raise ServiceError("百度返回路线与请求起终点不一致，不能用于沿途搜索")
    _verify_via(route, result, waypoints)
    return result


async def _fetch(client, url, parameters, provider, origin, destination, waypoints):
    try:
        response = await asyncio.wait_for(client.get(url, params=parameters), REQUEST_DEADLINE_S)
    except (httpx.RequestError, asyncio.TimeoutError):
        raise ServiceError("连接失败或请求超时") from None
    if not response.is_success:
        raise ServiceError(f"HTTP {response.status_code}")
    if len(response.content) > MAX_RESPONSE_BYTES:
        raise ServiceError("响应过大，无法安全处理")
    try:
        data = response.json()
    except ValueError:
        raise ServiceError("返回无效 JSON") from None
    if not isinstance(data, dict) or type(data.get("status")) is not int:
        raise ServiceError("缺少有效业务状态码")
    if data["status"] != 0:
        # Never echo provider message: it can include the key or coordinates.
        raise ServiceError(f"业务状态码 {data['status']}")
    body = data.get("result")
    routes = body.get("routes") if isinstance(body, dict) else None
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        raise ServiceError("没有返回可用驾车路线")
    route = routes[0]
    return {"duration_s": _metric(route.get("duration"), "耗时"),
            "distance_m": _metric(route.get("distance"), "距离"),
            "path": _path(route, origin, destination, waypoints), "provider": provider}


async def driving_route(origin: tuple[float, float], destination: tuple[float, float],
                        via: list[tuple[float, float]] | None = None) -> dict:
    """Get one real GCJ-02 driving route, in order, or raise ServiceError.

    Output is exactly duration_s:int, distance_m:int, path:list[(lat,lon)],
    provider:str. Fractional seconds/metres are conservatively rounded up.
    No free-form address, custom host, vehicle command, or logging is accepted.
    """
    origin, destination = _point(origin, "起点"), _point(destination, "终点")
    if via is not None and not isinstance(via, list):
        raise ServiceError("途经点必须为按顺序排列的坐标列表")
    if len(via or []) > 18:
        raise ServiceError("单次驾车规划最多支持十八个有序途经点")
    waypoints = [_point(point, "途经点") for point in via or []]
    ak = get_setting("BAIDU_MAP_AK")
    if not ak:
        raise ServiceError("请先配置 BAIDU_MAP_AK")
    parameters = {"origin": _format_point(origin), "destination": _format_point(destination),
                  "coord_type": "gcj02", "ret_coordtype": "gcj02", "steps_info": 1,
                  "output": "json", "ak": ak}
    if waypoints:
        parameters["waypoints"] = "|".join(_format_point(point) for point in waypoints)
    providers = [] if len(waypoints) > 10 else [(LITE_URL, "baidu_directionlite_v1", {"tactics": 0})]
    providers.append((STANDARD_URL, "baidu_direction_v2", {"alternatives": 0, "intelligent_plan": 0,
                                                          "tactics": 13, "cartype": 1}))
    failures = []
    flag = _private_request.set(True)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(6.0, connect=2.0), follow_redirects=False) as client:
            for url, provider, options in providers:
                try:
                    return await _fetch(client, url, {**parameters, **options}, provider, origin, destination, waypoints)
                except ServiceError as exc:
                    failures.append(f"{provider}: {exc}")
    except httpx.RequestError:
        raise ServiceError("百度驾车规划连接失败，未取得真实路线") from None
    finally:
        _private_request.reset(flag)
    raise ServiceError("百度驾车规划失败，未取得真实路线（" + "；".join(failures) + "）") from None


def summarize_route_traffic(route: dict) -> dict:
    """Summarize Baidu driving route duration, distance, and congestion segments."""
    duration_s = _metric(route.get("duration"), "耗时")
    distance_m = _metric(route.get("distance"), "距离")
    slow_m = jam_m = severe_m = 0
    jam_roads: list[str] = []
    slow_roads: list[str] = []
    for step in route.get("steps") or []:
        if not isinstance(step, dict):
            continue
        road = str(step.get("road_name") or "").strip()
        if not road and isinstance(step.get("road_names"), list) and step["road_names"]:
            road = str(step["road_names"][0] or "").strip()
        for cond in step.get("traffic_condition") or []:
            if not isinstance(cond, dict):
                continue
            status = cond.get("status")
            dist = cond.get("distance")
            if not isinstance(dist, (int, float)) or dist <= 0:
                continue
            if status == 4:
                severe_m += int(dist)
                if road and road not in jam_roads and len(jam_roads) < 2:
                    jam_roads.append(road)
            elif status == 3:
                jam_m += int(dist)
                if road and road not in jam_roads and len(jam_roads) < 2:
                    jam_roads.append(road)
            elif status == 2:
                slow_m += int(dist)
                if road and road not in slow_roads and len(slow_roads) < 2:
                    slow_roads.append(road)
    duration_min = max(1, round(duration_s / 60))
    distance_km = round(distance_m / 1000, 1)
    congested_m = severe_m + jam_m
    if congested_m >= 300:
        road_part = ("、".join(jam_roads) + "等路段") if jam_roads else "沿途部分路段"
        km = max(0.3, round(congested_m / 1000, 1))
        summary = f"预计耗时约 {duration_min} 分钟（{distance_km} 公里），{road_part}拥堵约 {km} 公里，请注意绕行或预留时间"
    elif slow_m >= 500:
        road_part = ("、".join(slow_roads) + "等路段") if slow_roads else "沿途部分路段"
        km = max(0.5, round(slow_m / 1000, 1))
        summary = f"预计耗时约 {duration_min} 分钟（{distance_km} 公里），{road_part}缓行约 {km} 公里，整体路况可控"
    else:
        summary = f"预计耗时约 {duration_min} 分钟（{distance_km} 公里），当前沿途路况基本畅通"
    return {
        "duration_s": duration_s,
        "distance_m": distance_m,
        "slow_m": slow_m,
        "jam_m": jam_m,
        "severe_m": severe_m,
        "summary": summary,
    }


async def driving_traffic(origin: tuple[float, float], destination: tuple[float, float],
                          via: list[tuple[float, float]] | None = None) -> dict:
    """Query Baidu driving v2 traffic summary without altering driving_route() contract."""
    origin, destination = _point(origin, "起点"), _point(destination, "终点")
    waypoints = [_point(point, "途经点") for point in (via or [])[:18]]
    ak = get_setting("BAIDU_MAP_AK")
    if not ak:
        raise ServiceError("请先配置 BAIDU_MAP_AK")
    parameters = {
        "origin": _format_point(origin),
        "destination": _format_point(destination),
        "coord_type": "gcj02",
        "ret_coordtype": "gcj02",
        "steps_info": 1,
        "alternatives": 0,
        "intelligent_plan": 0,
        "tactics": 13,
        "cartype": 1,
        "output": "json",
        "ak": ak,
    }
    if waypoints:
        parameters["waypoints"] = "|".join(_format_point(point) for point in waypoints)
    flag = _private_request.set(True)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(4.5, connect=2.0), follow_redirects=False) as client:
            response = await asyncio.wait_for(client.get(STANDARD_URL, params=parameters), 5.0)
        if not response.is_success:
            raise ServiceError(f"HTTP {response.status_code}")
        data = response.json()
        if not isinstance(data, dict) or data.get("status") != 0:
            raise ServiceError("百度路况接口返回异常")
        routes = (data.get("result") or {}).get("routes")
        if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
            raise ServiceError("未返回可用路线")
        return summarize_route_traffic(routes[0])
    except (httpx.RequestError, asyncio.TimeoutError, ValueError):
        raise ServiceError("实时路况查询超时或失败") from None
    finally:
        _private_request.reset(flag)
