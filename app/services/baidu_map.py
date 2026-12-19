from __future__ import annotations

import asyncio
import logging
import math
import re
import unicodedata

import httpx

from app.core.config import get_setting
from app.services.errors import ServiceError, connection_error, json_response


logger = logging.getLogger("uvicorn.error")
_ADMIN_PART = re.compile(r"[\u4e00-\u9fff]{1,10}?(?:特别行政区|自治区|自治州|地区|自治县|省|市|县|区|旗)")
_NAV_PREFIX = re.compile(r"^(?:请|麻烦|帮我|请帮我)?(?:安排去|导航到|导航去|前往)")
_NAV_SUFFIX = re.compile(r"的?(?:导航线路|导航路线|导航|线路|路线)$")


def _destination(query: str, region: str | None) -> tuple[str, str | None, bool]:
    text = query.strip()
    if not text:
        raise ServiceError("请提供要查找的地点")
    if re.search(r"天气|气温|降雨|天气预报", text):
        raise ServiceError("查天气请直接问当前天气；不能使用地点搜索代替天气查询")
    navigation = bool(_NAV_PREFIX.match(text))
    text = _NAV_PREFIX.sub("", text, count=1).strip()
    if navigation:
        text = _NAV_SUFFIX.sub("", text).strip()

    # Only infer an explicitly named administrative prefix. A short place name
    # such as 广德 is resolved as a city only when the caller asks to go there.
    end = 0
    while match := _ADMIN_PART.match(text, end):
        part = match.group()
        # These are common shop/category names, not city names. Preserve nearby
        # searches such as 超市 / 大润发超市 / 花鸟市场 / 城市广场.
        if part.endswith("市") and (len(part) < 3 or part.endswith(("超市", "夜市", "集市")) or text[match.end():].startswith("场")):
            break
        end = match.end()
    inferred = text[:end] or None
    selected = (region or inferred or "").strip() or None
    if selected:
        if selected in {"全国", "中国", "全球"} or not re.fullmatch(r"[\u4e00-\u9fff]{2,30}", selected):
            raise ServiceError("请提供明确的目的地城市或区县，不能使用全国范围搜索")
        if inferred and region:
            inferred_parts = {_area_name(part) for part in _region_parts(inferred)}
            selected_parts = {_area_name(part) for part in _region_parts(selected)}
            if not (inferred_parts <= selected_parts or selected_parts <= inferred_parts):
                raise ServiceError("地点中的行政区与指定 region 不一致，请确认目的地")
            if len(inferred_parts) > len(selected_parts):
                selected = inferred
        if inferred:
            text = text[end:].strip()
        # 广德 / 广德市 / 广德市区 all refer to an administrative destination,
        # rather than to shops whose names happen to contain 广德.
        if not text or text in {"区", "市区", "城区", "市中心", "县城", "中心"} or _same_area(text, selected):
            return selected, selected, True
    if navigation and not selected and re.fullmatch(r"[\u4e00-\u9fff]{2,8}", text):
        return text, None, True
    return text, selected, False


def _area_name(value: str) -> str:
    return re.sub(r"(?:特别行政区|自治区|自治州|自治县|省|市|县|区|旗)$", "", value)


def _same_area(left: str, right: str) -> bool:
    return left == right or _area_name(left) == _area_name(right)


def _region_parts(region: str) -> list[str]:
    parts = _ADMIN_PART.findall(region)
    if "".join(parts) != region:
        parts = [region]
    return parts


def _inside_region(item: dict, region: str) -> bool:
    parts = _region_parts(region)
    administrative = [str(item.get(key) or "") for key in ("province", "city", "area", "district")]
    address = str(item.get("address") or item.get("formatted_address") or "")
    # Region search may return nationwide city suggestions for an unrecognized
    # region. Require returned administrative data/address to confirm the area.
    return all(any(_same_area(part, value) for value in administrative if value) or part in address for part in parts)


def _coordinates(item: dict) -> tuple[float, float] | None:
    location = item.get("location")
    if not isinstance(location, dict):
        return None
    lat, lon = location.get("lat"), location.get("lng")
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in (lat, lon)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def _check_response(data: object) -> dict:
    if not isinstance(data, dict) or data.get("status") != 0:
        status = data.get("status") if isinstance(data, dict) else "invalid"
        raise ServiceError(f"百度地图查询失败 (状态码 {status})")
    return data


async def _administrative_destination(query: str, region: str | None, ak: str) -> dict:
    params = {"address": query, "output": "json", "ret_coordtype": "gcj02ll", "ak": ak}
    if region:
        params["city"] = region
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            data = _check_response(json_response(await client.get("https://api.map.baidu.com/geocoding/v3/", params=params), "百度地图"))
    except httpx.RequestError as exc:
        raise connection_error("百度地图") from exc
    result = data.get("result")
    if not isinstance(result, dict) or result.get("level") not in {"城市", "区县"} or not _coordinates(result):
        raise ServiceError("未能确认目的地城市或区县；请提供完整行政区名称，不会改为附近同名商店")
    lat, lon = _coordinates(result)
    return {
        "ok": True, "status": 0, "coordinate_system": "gcj02ll",
        "search_mode": "administrative_destination", "region": query,
        "message": "这是行政区中心点；如需具体地址，请继续指定地点。",
        "pois": [{"name": query, "address": query + "（行政区中心）", "rating": None,
                  "distance_m": None, "lat": lat, "lon": lon, "kind": "administrative_area"}],
    }


def _matches_query(query: str, item: dict) -> bool:
    """Do not let a fuzzy POI silently stand in for the requested brand/category."""
    subject, _, _ = _destination(query, None)
    key = lambda value: re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).casefold()
    wanted = key(subject)
    if not wanted:
        return False
    if key(item.get("name")).startswith(wanted):
        return True
    detail = item.get("detail_info")
    detail = detail if isinstance(detail, dict) else {}
    # A category search can match a classified POI (e.g. 咖啡 -> 咖啡厅)
    # without inventing a translation or accepting an unrelated brand.
    tags = item.get("tag") or detail.get("tag") or ""
    return wanted in key(tags)


def map_fields(query, region=None):
    """Live supplies a POI and, separately, its area. Do not classify the utterance again."""
    text, area = query.strip(), (region or "").strip()
    if area:
        return text, area, _same_area(text, area)
    # Some clients provide a municipality inline instead of a region field.
    # A complete POI ending in 区 must still be looked up as a place.
    prefix = _ADMIN_PART.match(text)
    if prefix and prefix.end() >= 3 and prefix.end() < len(text) and prefix.group().endswith(("省", "市", "县")):
        return text[prefix.end():].strip(), prefix.group(), False
    return text, None, False


_RETAIL_FILLER = re.compile(r"(?i)(?<![A-Za-z])store(?![A-Za-z])|官方旗舰店|旗舰店|直营店|专卖店|零售店|体验店")


def _normalize_store_term(term: str) -> str:
    cleaned = _RETAIL_FILLER.sub(" ", term)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) >= 3 and cleaned.endswith("店") and not cleaned.endswith(("酒店", "饭店", "书店", "药店", "商店", "花店")):
        cleaned = cleaned[:-1].strip()
    return cleaned


def _search_terms(query, region):
    """Keep the original name, including places named after their city."""
    terms = [query]
    short = query
    for part in _region_parts(region):
        for prefix in (part, _area_name(part)):
            if prefix and short.startswith(prefix) and short[len(prefix):].strip():
                short = short[len(prefix):].strip()
                break
    if short != query:
        terms.append(short)
    for base in reversed(list(terms)):
        norm = _normalize_store_term(base)
        if len(norm) >= 2 and norm not in terms:
            terms.append(norm)
    return terms[:3]


async def _discover(query, region, lat, lon, coord_type):
    """Named destinations need address suggestions as well as the POI index.
    Keep both lists for the model. A list for spoken selection is a later step.
    """
    from app.services import local_places

    center = None
    async with httpx.AsyncClient(timeout=4) as client:
        if region:
            city = next((p for p in _region_parts(region) if p.endswith("市")), "")
        else:
            center = (lat, lon, coord_type)
            region, city = await local_places._area(client, *center)
        scope = _region_parts(region)[-1]
        terms = _search_terms(query, region)
        results = await asyncio.gather(*(
            local_places._find(client, (city or scope) if suggest else scope, term,
                               suggestion=suggest, center=center if suggest else None)
            for term in terms for suggest in (True, False)
        ), return_exceptions=True)
        if not any(isinstance(rows, list) for rows in results):
            raise ServiceError("百度地点提示和区域检索均不可用，尚未发送导航")
    seen, pois = set(), []
    for rows in results:
        if not isinstance(rows, list):
            continue
        for item in rows:
            if not isinstance(item, dict) or not _coordinates(item):
                continue
            name = str(item.get("name") or "").strip()
            if not name or not local_places._in_area(item, region) or (city and not local_places._in_area(item, city)):
                continue
            y, x = _coordinates(item)
            uid = item.get("uid")
            key = (name, round(y, 5), round(x, 5))
            if key in seen or (isinstance(uid, str) and uid and uid in seen):
                continue
            seen.add(key)
            if isinstance(uid, str) and uid:
                seen.add(uid)
            detail = item.get("detail_info")
            detail = detail if isinstance(detail, dict) else {}
            area = "".join(str(item.get(k) or "") for k in ("city", "district" if item.get("district") else "area", "town"))
            address = str(item.get("address") or "")
            pois.append({"name": name, "address": address if area in address else (area + " " + address).strip(),
                         "tag": item.get("tag") or detail.get("tag"), "lat": y, "lon": x})
    counts = [len(rows) if isinstance(rows, list) else -1 for rows in results]
    logger.info("destination scope=%s counts=%s merged=%d",
                "current_county" if center else "specified", counts, len(pois))
    return {"ok": True, "status": 0, "search_mode": "discovery", "region": region,
            "coordinate_system": "gcj02ll", "pois": pois}


async def search_poi(query: str, lat: float, lon: float, radius: int | None = None, region: str | None = None,
                     *, coord_type: int = 2, nearest: bool = False, discover: bool = False) -> dict:
    if type(coord_type) is not int or coord_type not in (1, 2):
        raise ServiceError("地点查询缺少可核实的坐标类型")
    scope_search = discover and radius is None and not nearest
    if radius is None:
        radius = 50000 if nearest else 10000
    if type(radius) is not int or not 1 <= radius <= 50000:
        raise ServiceError("附近搜索半径必须在1到50000米之间")
    query, region, administrative = (map_fields if discover else _destination)(query, region)
    ak = get_setting("BAIDU_MAP_AK")
    if not ak:
        raise ServiceError("请先配置 BAIDU_MAP_AK")
    if administrative:
        return await _administrative_destination(query, region, ak)
    if scope_search:
        return await _discover(query, region, lat, lon, coord_type)
    params = {
        "query": query,
        "output": "json",
        "scope": 2,
        "coord_type": coord_type,
        "ret_coordtype": "gcj02ll",
        "page_size": 20 if discover else 10 if region else 5,
        "ak": ak,
    }
    if region:
        # V3 supports strict province/city/county searches. No vehicle location
        # or nearby radius is sent when the user specifies another city.
        url = "https://api.map.baidu.com/place/v3/region"
        params.update({"region": region, "region_limit": "true"})
    else:
        url = "https://api.map.baidu.com/place/v2/search"
        params.update({"location": f"{lat},{lon}", "radius": radius, "radius_limit": "true",
                       "filter": "sort_name:overall_rating|sort_rule:0"})
        if nearest:
            params.update(center=params["location"], filter="sort_name:distance|sort_rule:1",
                          radius_limit="true", page_size=20)
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            data = _check_response(json_response(await client.get(url, params=params), "百度地图"))
    except httpx.RequestError as exc:
        # httpx exceptions include the request URL (and therefore AK); do not log it.
        raise connection_error("百度地图") from exc
    results = data.get("results")
    if not isinstance(results, list):
        raise ServiceError("百度地图未返回有效地点列表")
    pois = []
    for item in results:
        if (not isinstance(item, dict) or not _coordinates(item) or (region and not _inside_region(item, region))
                or (nearest and not discover and not _matches_query(query, item))):
            continue
        detail = item.get("detail_info")
        detail = detail if isinstance(detail, dict) else {}
        latitude, longitude = _coordinates(item)
        distance = detail.get("distance")
        if isinstance(distance, str) and re.fullmatch(r"\d+(?:\.\d+)?", distance):
            distance = float(distance)
        if type(distance) not in (int, float) or not math.isfinite(distance) or distance < 0:
            distance = None
        if not region and distance is not None and distance > radius:
            continue
        pois.append({"name": item.get("name"), "address": item.get("address"),
                     "rating": detail.get("overall_rating"), "distance_m": distance,
                     "tag": item.get("tag") or detail.get("tag"),
                     "lat": latitude, "lon": longitude})
    if nearest and not region:
        pois.sort(key=lambda poi: poi["distance_m"] if poi["distance_m"] is not None else math.inf)
    response = {
        "ok": True,
        "status": 0,
        "coordinate_system": "gcj02ll",
        "search_mode": "region" if region else "nearby",
        "search_radius_m": None if region else radius,
        "pois": pois if discover else pois[:5],
    }
    if region:
        response["region"] = region
        if not pois:
            response["message"] = "指定行政区内没有找到可确认的地点；未改为附近或全国搜索，请补充详细地址。"
    return response
