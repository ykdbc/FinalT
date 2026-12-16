"""Find real POIs along a driving polyline and measure complete route options.

All coordinates in this module are GCJ-02 (latitude, longitude). Geometry only
selects a bounded set to investigate: the reported costs always come from the
routing service, and are comparable only within the same routing provider.
"""
from __future__ import annotations

import asyncio
from bisect import bisect_right
from itertools import permutations, product
import math
import unicodedata

from app.services import baidu_map
from app.services.errors import ServiceError


_MAX_SEARCHES_PER_STOP = 4
_MAX_CANDIDATES_PER_STOP = 4
_MAX_ROUTE_OPTIONS = 8
_MAX_CONCURRENCY = 3
_POSITION_BANDS = {"early": (0.0, 0.4), "along": (0.0, 1.0), "late": (0.6, 1.0)}
_PROVIDERS = {"baidu_directionlite_v1", "baidu_direction_v2"}


def _coordinate(value: object) -> tuple[float, float]:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ServiceError("路线缺少有效坐标")
    lat, lon = value
    if any(type(n) not in (int, float) or not math.isfinite(n) for n in (lat, lon)):
        raise ServiceError("路线缺少有效坐标")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ServiceError("路线坐标超出有效范围")
    return float(lat), float(lon)


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    a_lat, b_lat = math.radians(a[0]), math.radians(b[0])
    d_lat, d_lon = b_lat - a_lat, math.radians(b[1] - a[1])
    h = math.sin(d_lat / 2) ** 2 + math.cos(a_lat) * math.cos(b_lat) * math.sin(d_lon / 2) ** 2
    return 12742000 * math.asin(math.sqrt(min(1.0, max(0.0, h))))


def _polyline(route: dict) -> tuple[list[tuple[float, float]], list[float]]:
    source = route.get("path")
    if not isinstance(source, list) or len(source) < 2:
        raise ServiceError("没有可核实的真实道路路径，不能沿直线猜测途经点")
    points, lengths = [], [0.0]
    for value in source:
        point = _coordinate(value)
        if points:
            segment = _distance(points[-1], point)
            if segment < 0.01:
                continue
            lengths.append(lengths[-1] + segment)
        points.append(point)
    if len(points) < 2 or lengths[-1] <= 0:
        raise ServiceError("没有可核实的真实道路路径，不能沿直线猜测途经点")
    return points, lengths


def _point_at(points: list, lengths: list[float], progress: float) -> tuple[float, float]:
    distance = lengths[-1] * min(1.0, max(0.0, progress))
    segment = min(len(points) - 2, max(0, bisect_right(lengths, distance) - 1))
    share = (distance - lengths[segment]) / (lengths[segment + 1] - lengths[segment])
    start, end = points[segment], points[segment + 1]
    return start[0] + share * (end[0] - start[0]), start[1] + share * (end[1] - start[1])


def _project(point: tuple[float, float], points: list, lengths: list[float]) -> tuple[float, float]:
    """Return road arc-length progress and lateral metres, never endpoint distance."""
    best_distance, best_progress = math.inf, 0.0
    for index, (a, b) in enumerate(zip(points, points[1:])):
        latitude = math.radians((a[0] + b[0] + point[0]) / 3)
        scale_x = 111195.08 * math.cos(latitude)
        ax, ay = (a[1] - point[1]) * scale_x, (a[0] - point[0]) * 111195.08
        bx, by = (b[1] - point[1]) * scale_x, (b[0] - point[0]) * 111195.08
        dx, dy = bx - ax, by - ay
        denominator = dx * dx + dy * dy
        share = min(1.0, max(0.0, -(ax * dx + ay * dy) / denominator)) if denominator else 0.0
        offset = math.hypot(ax + share * dx, ay + share * dy)
        if offset < best_distance:
            best_distance = offset
            best_progress = (lengths[index] + share * (lengths[index + 1] - lengths[index])) / lengths[-1]
    return min(1.0, max(0.0, best_progress)), best_distance


def _normal_name(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def _same_place(a: dict, b: dict) -> bool:
    metres = _distance((a["lat"], a["lon"]), (b["lat"], b["lon"]))
    return metres < 8 or (metres < 60 and _normal_name(a["name"]) == _normal_name(b["name"]))


def _metrics(route: object) -> dict:
    if not isinstance(route, dict) or route.get("provider") not in _PROVIDERS:
        raise ServiceError("驾车路线来源无法核实")
    if any(type(route.get(key)) is not int or route[key] <= 0 for key in ("duration_s", "distance_m")):
        raise ServiceError("驾车路线缺少真实耗时或距离")
    _polyline(route)
    return route


async def _driving_route(origin: tuple, destination: tuple, via: list | None = None) -> dict:
    # Keep the dependency lazy so callers can load tools before route setup.
    from app.services.driving_map import driving_route
    return await driving_route(origin, destination, via=via)


def _shortlist(candidates: list[dict], band: tuple[float, float]) -> list[dict]:
    ranked = sorted(candidates, key=lambda item: item["_lateral"])
    selected, occupied = [], set()
    width = band[1] - band[0]
    # Keep coverage across the requested portion, instead of keeping several
    # adjacent branches merely because their search circles overlapped.
    for candidate in ranked:
        bucket = min(3, int((candidate["_progress"] - band[0]) / width * 4))
        if bucket not in occupied:
            selected.append(candidate)
            occupied.add(bucket)
    for candidate in ranked:
        if candidate not in selected:
            selected.append(candidate)
    return selected[:_MAX_CANDIDATES_PER_STOP]


class StopSearchMiss(ServiceError):
    """Only map evidence, never a partially usable itinerary."""

    def __init__(self, misses, available=()):
        self.misses = misses
        self.available = available
        super().__init__("尚未找到全部途经点：" + "、".join(item["query"] for item in misses))


async def _find_candidates(request: dict, points: list, lengths: list[float], destination: dict,
                           semaphore: asyncio.Semaphore) -> list[dict]:
    band = _POSITION_BANDS[request["position"]]
    road_length = lengths[-1]
    span = road_length * (band[1] - band[0])
    count = min(_MAX_SEARCHES_PER_STOP, max(1, math.ceil(span / 25000)))
    centres = [band[0] + (i + 0.5) * (band[1] - band[0]) / count for i in range(count)]
    centres.sort(key=lambda position: abs(position - (band[0] + band[1]) / 2))
    if request["position"] == "early":
        centres.insert(0, 0.0)
    elif request["position"] == "late":
        centres.insert(0, 1.0)
    corridor = min(15000.0, max(750.0, road_length * 0.08))
    base_radius = min(50000, math.ceil(span / (2 * count) + corridor))
    candidates: list[dict] = []
    # A regional query is already area-wide; repeating it at each sample would
    # return the same candidates and waste calls. Project those results as usual.
    if request.get("region"):
        centres = centres[:1]
    answered = False
    searches = 0
    # Search the route by distance first and use a second ranking when
    # coverage is empty. The model sees names, addresses, tags and costs.
    fallback = [centres[0]]
    if request.get("prefer_early"):
        # Early pickup inferred from the purpose is a preference. Explicit
        # times are never relaxed. Search later on the same measured path last.
        fallback.append((band[1] + 1.0) / 2)
    while centres or (fallback and not candidates):
        nearest = bool(centres)
        progress = (centres if nearest else fallback).pop(0)
        if not nearest and request.get("prefer_early") and progress > band[1]:
            band = _POSITION_BANDS["along"]
        centre = _point_at(points, lengths, progress)
        # If earlier samples gave no usable coverage, widen the next circle and
        # corridor. This remains bounded by the provider's 50 km search limit.
        expansion = 1.75 if searches and not candidates else 1.0
        radius = min(50000, math.ceil(base_radius * expansion))
        lateral_limit = min(25000.0, corridor * expansion)
        searches += 1
        if searches >= _MAX_SEARCHES_PER_STOP:
            centres.clear()
        try:
            async with semaphore:
                result = await baidu_map.search_poi(request["query"], *centre, radius=radius,
                                                    region=request.get("region"), coord_type=2, nearest=nearest, discover=True)
        except ServiceError:
            result = {}
        if (isinstance(result, dict) and result.get("ok") is not False and result.get("coordinate_system") == "gcj02ll"
                and isinstance(result.get("pois"), list)):
            answered = True
            for raw in result["pois"]:
                if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
                    continue
                try:
                    lat, lon = _coordinate((raw.get("lat"), raw.get("lon")))
                except ServiceError:
                    continue
                if raw.get("kind") == "administrative_area":
                    continue
                candidate = {"name": raw["name"].strip(), "address": str(raw.get("address") or ""),
                             "lat": lat, "lon": lon}
                if raw.get("tag"):
                    candidate["tag"] = str(raw["tag"])[:80]
                road_progress, lateral = _project((lat, lon), points, lengths)
                if not (band[0] <= road_progress <= band[1]) or lateral > lateral_limit:
                    continue
                if not request.get("region") and _distance(centre, (lat, lon)) > radius:
                    continue
                # Different businesses can share a mall entrance. Retain the
                # names for selection, but never send that point twice.
                if _same_place(candidate, destination) or any(
                        _normal_name(candidate["name"]) == _normal_name(old["name"])
                        and _same_place(candidate, old) for old in candidates):
                    continue
                candidate.update(_progress=road_progress, _lateral=lateral)
                candidates.append(candidate)
        # Short routes may need a second, broader search; never turn an empty
        # nearby result into a fabricated stop or an unrelated fuzzy match.
        if not centres and not candidates and searches == 1 and not request.get("region") and radius < 50000:
            centres.append(progress)
    if not candidates:
        if not answered:
            raise ServiceError("途经点地图查询未成功，无法核实完整路线，尚未发送")
        raise StopSearchMiss([{key: value for key, value in request.items() if value}])
    shortlist = _shortlist(candidates, band)
    # Keep the closest option even when several branches share a progress bucket.
    if request["position"] != "along":
        anchor = points[0] if request["position"] == "early" else points[-1]
        closest = min(candidates, key=lambda p: _distance(anchor, (p["lat"], p["lon"])))
        if closest not in shortlist:
            shortlist[-1] = closest
    # Geometry controls only the initial measurement budget. Retain all
    # eligible Baidu POIs for the model, even when outside the shortlist.
    return shortlist + [candidate for candidate in candidates if candidate not in shortlist]


def _combination_rank(stops: tuple, road_length: float) -> float:
    backtracking = sum(max(0.0, a["_progress"] - b["_progress"]) for a, b in zip(stops, stops[1:]))
    return 2 * sum(stop["_lateral"] for stop in stops) + 2 * road_length * backtracking


def _same_route(a: tuple, b: tuple) -> bool:
    return all(_same_place(first, second) for first, second in zip(a, b))


def _flexible_combinations(combinations: list[tuple], requests: list[dict],
                           origin: tuple, road_length: float) -> list[tuple]:
    """Spend the route budget across orders before adding branch alternatives.

    The first comparison uses the same real stores in every order, so even six
    orders cannot be starved by one order's many branch combinations. With two
    demands every additional comparison also measures both directions.
    """
    orders = list(permutations(range(len(requests))))
    if len(orders) == 1:
        return combinations[:_MAX_ROUTE_OPTIONS]

    def ordered(combination: tuple, order: tuple) -> tuple:
        return tuple(combination[index] for index in order)

    def joint_rank(combination: tuple) -> float:
        return sum(_combination_rank(ordered(combination, order), road_length) for order in orders)

    ranked = sorted(combinations, key=joint_rank)
    early = [index for index, request in enumerate(requests) if request["position"] == "early"]
    anchors = {}
    if early:
        # _find_candidates retains the close-to-departure branch. Reserve an
        # actual measurement for it as well: lateral-only combination ranking
        # could otherwise exclude it from all eight requests.
        anchors = {index: min((combination[index] for combination in combinations),
                              key=lambda stop: _distance(origin, (stop["lat"], stop["lon"])))
                   for index in early}
        seed = min(ranked, key=lambda combination: (
            -sum(_same_place(combination[index], anchors[index]) for index in early),
            sum(_distance(origin, (combination[index]["lat"], combination[index]["lon"])) for index in early),
            joint_rank(combination),
        ))
    else:
        seed = ranked[0]
    selected = [ordered(seed, order) for order in orders]

    def early_coverage(combination: tuple) -> set[int]:
        return {index for index, anchor in anchors.items() if _same_place(combination[index], anchor)}

    covered = early_coverage(seed)

    def already_measured(combination: tuple) -> bool:
        return any(_same_route(combination, previous) for previous in selected)

    if len(orders) == 2:
        while len(selected) + len(orders) <= _MAX_ROUTE_OPTIONS:
            available = [combination for combination in ranked
                         if not any(already_measured(ordered(combination, order)) for order in orders)]
            if not available:
                break
            combination = min(available, key=lambda item: (-len(early_coverage(item) - covered), joint_rank(item)))
            selected.extend(ordered(combination, order) for order in orders)
            covered.update(early_coverage(combination))
        return selected

    # Three demands consume six measurements in the first round. Give the two
    # spare requests to different orders' unmeasured alternatives, first covering
    # any conflicting early anchors, then improving the geometric comparison.
    supplemented = set()
    while len(selected) < _MAX_ROUTE_OPTIONS:
        alternatives = []
        for order in orders:
            if order in supplemented:
                continue
            available = [combination for combination in combinations
                         if not already_measured(ordered(combination, order))]
            if not available:
                continue
            combination = min(available, key=lambda item: (
                -len(early_coverage(item) - covered), _combination_rank(ordered(item, order), road_length)))
            improvement = (_combination_rank(ordered(combination, order), road_length)
                           - _combination_rank(ordered(seed, order), road_length))
            alternatives.append((-len(early_coverage(combination) - covered), improvement, order, combination))
        if not alternatives:
            break
        _, _, order, combination = min(alternatives, key=lambda item: item[:2])
        selected.append(ordered(combination, order))
        covered.update(early_coverage(combination))
        supplemented.add(order)
    return selected


def _route_stops(points):
    return [{key: stop[key] for key in ("name", "address", "lat", "lon", "tag") if key in stop}
            for stop in points]


class RouteOptions(list):
    """Initial driving measurements plus this search's unabridged POI pools."""

    def __init__(self, measured, pools, flexible_order, measure):
        super().__init__(measured)
        self.places = [(group, point) for group, pool in enumerate(pools, 1) for point in pool]
        self._groups = list(range(1, len(pools) + 1))
        self._flexible = flexible_order
        self._measure = measure

    async def measure_selection(self, ids):
        # IDs index only the exact map records seen in this request. No model
        # coordinates or estimated costs can enter the navigation payload.
        if (len(ids) != len(self._groups)
                or any(type(i) is not int or not 1 <= i <= len(self.places) for i in ids)):
            raise ServiceError("路线地点编号无效，未发送导航")
        groups, points = zip(*(self.places[i - 1] for i in ids))
        if (sorted(groups) if self._flexible else list(groups)) != self._groups:
            raise ServiceError("路线未按要求覆盖每个途经点，未发送导航")
        if any(_same_place(a, b) for i, a in enumerate(points) for b in points[i+1:]):
            raise ServiceError("路线包含重复的途经点，未发送导航")
        for item in self:
            if all((p["lat"], p["lon"]) == (q["lat"], q["lon"]) for p, q in zip(item["stops"], points)):
                return {**item, "stops":_route_stops(points)}
        result = await self._measure(points)
        if not result:
            raise ServiceError("没有取得所选全部地点的可核实驾车路线，未发送导航")
        return result


async def build_options(origin: tuple[float, float], destination: dict, stops: list[dict], *,
                        flexible_order: bool = False) -> list[dict]:
    """Pre-measure up to eight routes and retain the pools for a final alternative.

    Sampling is a bounded search, not a claim to exhaust every business on a
    route. A returned option has real map places and measured routing costs;
    callers still choose/confirm an option before sending vehicle navigation.
    """
    start = _coordinate(origin)
    if type(flexible_order) is not bool:
        raise ServiceError("途经顺序选项必须是布尔值")
    if not isinstance(destination, dict) or not isinstance(destination.get("name"), str) or not destination["name"].strip():
        raise ServiceError("请先明确并核实真实终点")
    end = _coordinate((destination.get("lat"), destination.get("lon")))
    endpoint = {"name": destination["name"].strip(), "address": str(destination.get("address") or ""),
                "lat": end[0], "lon": end[1]}
    if not isinstance(stops, list) or not 1 <= len(stops) <= 3:
        raise ServiceError("沿途规划需要1到3项途经需求")
    requests = []
    for item in stops:
        if (not isinstance(item, dict) or not isinstance(item.get("query"), str) or not item["query"].strip()
                or not isinstance(item.get("position"), str) or item["position"] not in _POSITION_BANDS):
            raise ServiceError("途经需求必须包含地点查询词和 early、along 或 late 路段")
        region = item.get("region")
        if region is not None and (not isinstance(region, str) or not region.strip()):
            raise ServiceError("途经地区必须是明确的行政区名称")
        requests.append({"query": item["query"].strip(), "position": item["position"],
                         "region": region.strip() if region else None,
                         "prefer_early": item.get("prefer_early") is True and item["position"] == "early" and not region})
    baseline = _metrics(await _driving_route(start, end))
    points, lengths = _polyline(baseline)
    semaphore = asyncio.Semaphore(_MAX_CONCURRENCY)
    pools = await asyncio.gather(*(_find_candidates(request, points, lengths, endpoint, semaphore)
                                   for request in requests), return_exceptions=True)
    missing, available = [], []
    for request, pool in zip(requests, pools):
        if isinstance(pool, StopSearchMiss):
            missing.extend(pool.misses)
        elif isinstance(pool, BaseException):
            raise pool
        else:
            available.append({"query": request["query"], "name": pool[0]["name"]})
    if missing:
        raise StopSearchMiss(missing, available)
    shortlist = [pool[:_MAX_CANDIDATES_PER_STOP] for pool in pools]
    combinations = [combination for combination in product(*shortlist)
                    if not any(_same_place(a, b) for i, a in enumerate(combination) for b in combination[i + 1:])]
    combinations.sort(key=lambda combination: _combination_rank(combination, lengths[-1]))
    if not combinations:
        raise ServiceError("未找到符合途经顺序的不同真实地点，请调整途经需求")

    async def measure(combination: tuple) -> dict | None:
        try:
            async with semaphore:
                route = _metrics(await _driving_route(start, end, via=[(stop["lat"], stop["lon"]) for stop in combination]))
        except ServiceError:
            return None
        if route["provider"] != baseline["provider"]:
            return None
        return {
            "stops": _route_stops(combination),
            "duration_s": route["duration_s"], "distance_m": route["distance_m"],
            "extra_s": route["duration_s"] - baseline["duration_s"],
            "extra_m": route["distance_m"] - baseline["distance_m"],
            "progress": [round(stop["_progress"], 6) for stop in combination],
        }

    selected = (_flexible_combinations(combinations, requests, start, lengths[-1]) if flexible_order
                else combinations[:_MAX_ROUTE_OPTIONS])
    measured = await asyncio.gather(*(measure(combination) for combination in selected))
    options = [option for option in measured if option is not None]
    extra = any(len(pool) > _MAX_CANDIDATES_PER_STOP for pool in pools) or len(combinations) > len(selected)
    if not options and not extra:
        raise ServiceError("未取得与基准同来源的真实途经驾车路线，不能估算或宣称已规划成功")
    options.sort(key=lambda option: (option["extra_s"], option["extra_m"]))
    return RouteOptions(options, pools, flexible_order, measure)
