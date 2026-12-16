"""Ground a structured locality in Baidu's county and city results.

The caller owns intent and submission. A generated acronym or approximate
spelling alone is never a destination. Coordinates come from Baidu only.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from difflib import SequenceMatcher
import logging
import re
import unicodedata

import httpx
from pypinyin import lazy_pinyin

from app.core.config import get_setting
from app.services import baidu_map as maps, place_audio
from app.services.errors import ServiceError, connection_error, json_response

logger = logging.getLogger("uvicorn.error")
_TOWN = re.compile(r"^(.{1,12}?(?:街道|乡|镇))(.+)$")
_SUFFIXES = ("村", "镇", "乡", "街道", "社区", "屯", "自然村")


@dataclass(frozen=True)
class Locality:
    name: str
    town: str
    region: str
    initials: str = ""
    scope_unverified: bool = False


def normalize_initials(value):
    if not isinstance(value, str):
        raise ServiceError("末级地名的拼音首字母无效")
    compact = re.sub(r"[\s.、,，·-]", "", unicodedata.normalize("NFKC", value)).lower()
    if value.strip() and not re.fullmatch("[a-z]{1,32}", compact):
        raise ServiceError("请逐字读出末级地名的拼音首字母")
    return compact


def acronym(name):
    return "".join(part[0] for part in _sound(name) if part)


def parse(query, region=None, *, locality=False, initials=""):
    """Split administrative fields in map data, never classify the user's speech."""
    name = re.sub(r"[\s，,、]", "", query)
    area = re.sub(r"[\s，,、]", "", region or "")
    initials = normalize_initials(initials)
    if initials and name.lower().endswith(initials) and len(name) > len(initials):
        name = name[:-len(initials)]
    if not (locality or initials or name.endswith(_SUFFIXES)):
        return None
    if area and name.startswith(area) and name != area:
        name = name[len(area):]
    # Townships are below the level accepted by place/v3/region.
    town = ""
    if area.endswith(("乡", "镇", "街道")):
        parts = maps._ADMIN_PART.findall(area)
        prefix = "".join(parts)
        town, area = area[len(prefix):], prefix
    # A terminal 社区 is a locality, not a county ending in 区.
    community = name.endswith("社区")
    name, area, admin = maps._destination(name[:-1] if community else name, area or None)
    if community:
        name += "区"
    if admin:
        return None
    m = _TOWN.match(name)
    if m:
        explicit, name = m.groups()
        if town and _sound(town) != _sound(explicit):
            raise ServiceError("目的地的乡镇信息不一致，尚未发送导航")
        town = explicit
        name = name.removeprefix("的")
    if not name or len(name) > 48 or len(town) > 24:
        raise ServiceError("请提供具体地名，尚未发送导航")
    return Locality(name, town, area or "", initials)


def _sound(text):
    return tuple(lazy_pinyin(text.lower(), errors="ignore"))


def _contains(utterance, syllables):
    return bool(syllables) and any(utterance[i:i+len(syllables)] == syllables
                                   for i in range(len(utterance) - len(syllables) + 1))


async def _get(client, path, **params):
    key = get_setting("BAIDU_MAP_AK")
    if not key:
        raise ServiceError("请先配置 BAIDU_MAP_AK")
    try:
        response = await client.get("https://api.map.baidu.com/" + path,
                                    params={"ak": key, "output": "json", **params})
        return maps._check_response(json_response(response, "百度地图"))
    except httpx.RequestError as exc:
        raise connection_error("百度地图") from exc


async def _area(client, lat, lon, coord_type):
    data = await _get(client, "reverse_geocoding/v3/", location=f"{lat},{lon}",
                      coordtype="wgs84ll" if coord_type == 1 else "gcj02ll", extensions_town="true")
    place = (data.get("result") or {}).get("addressComponent") or {}
    city, county = place.get("city"), place.get("district")
    if not isinstance(city, str) or not city or not isinstance(county, str) or not county:
        raise ServiceError("百度地图未返回所在地市县，请补充目的地区县")
    return county, city


async def _find(client, scope, word, *, suggestion=False, center=None):
    path = "place/v3/suggestion" if suggestion else "place/v3/region"
    extra = {} if suggestion else {"scope": 2, "page_size": 20}
    if suggestion and center:
        lat, lon, coord_type = center
        extra.update(location=f"{lat},{lon}", coord_type=coord_type)
    data = await _get(client, path, region=scope, region_limit="true", query=word,
                      ret_coordtype="gcj02ll", **extra)
    rows = data.get("results", data.get("result") if suggestion else None)
    if not isinstance(rows, list):
        raise ServiceError("百度地图未返回有效地点列表")
    return rows


def _in_area(row, region):
    for part in maps._region_parts(region):
        field = ""
        if part.endswith(("省", "自治区")):
            field = row.get("province")
        elif part.endswith("市"):
            if maps._same_area(part, str(row.get("area") or row.get("district") or "")):
                continue
            field = row.get("city")
        elif part.endswith(("区", "县", "旗")):
            field = row.get("area") or row.get("district")
        if field and not maps._same_area(str(field), part):
            return False
    return maps._inside_region(row, region)


def _town_from_row(row, requested):
    detail = row.get("detail_info") or {}
    town = row.get("town") or (detail.get("town") if isinstance(detail, dict) else "")
    if town or not requested:
        return str(town or "").strip()
    # Suggestions sometimes give the full administrative address but no town
    # field. A mention elsewhere in the address (e.g. a stop name) is weaker.
    for address in (row.get("address"), row.get("formatted_address")):
        if isinstance(address, str):
            prefix, found, _ = address.strip().partition(requested)
            if found and (not prefix or any(
                    row.get(k) and prefix.endswith(str(row[k])) for k in ("district", "area"))):
                return requested
    return ""


async def _verify_town(client, row, region, city):
    lat, lon = maps._coordinates(row)
    data = await _get(client, "reverse_geocoding/v3/", location=f"{lat},{lon}",
                      coordtype="gcj02ll", extensions_town="true")
    area = (data.get("result") or {}).get("addressComponent") or {}
    if (area.get("town") and _in_area(area, region) and (not city or _in_area(area, city))):
        return {**row, "town": area["town"]}
    return None


def _candidates(rows, target, region, city, *, missing_town=None):
    unique = {}
    for row in rows:
        if not isinstance(row, dict) or not maps._coordinates(row):
            continue
        name = str(row.get("name") or "").strip()
        town = _town_from_row(row, target.town)
        if not name or not _in_area(row, region) or (city and not _in_area(row, city)):
            continue
        # A driver-supplied spelling is a hard constraint, not a ranking hint.
        if target.initials and (not re.fullmatch(r"[\u3400-\u9fff]+", name)
                                or acronym(name) != target.initials):
            continue
        if target.town and town and _sound(town) != _sound(target.town):
            continue
        # Do not turn a village into a nearby bus stop, village office or shop.
        detail = row.get("detail_info") or {}
        tag = str(row.get("tag") or (detail.get("tag") if isinstance(detail, dict) else "") or "")
        if target.name.endswith("村") and (not name.endswith("村") or
                (tag and not any(k in tag for k in ("村庄", "行政地标", "地名", "居民地")))):
            continue
        lat, lon = maps._coordinates(row)
        address = str(row.get("address") or "")
        area = "".join(str(row.get(k) or "") for k in ("city", "area" if row.get("area") else "district")) + town
        key = row.get("uid") or (name, round(lat, 5), round(lon, 5))
        if not isinstance(key, (str, tuple)):
            continue
        if target.town and not town:
            if missing_town is not None:
                missing_town.setdefault(key, row)
            continue
        unique.setdefault(key, dict(name=name, address=address if area in address else (area + " " + address).strip(),
                                    lat=lat, lon=lon, town=town, tag=tag))
    return list(unique.values())


async def search(target, lat, lon, *, coord_type=2):
    """Use county search for characters/full pinyin, city suggestion for initials."""
    if type(coord_type) is not int or coord_type not in (1, 2):
        raise ServiceError("无法核实当前位置坐标系")
    async with httpx.AsyncClient(timeout=3.5) as client:
        center = None
        if target.region:
            region = target.region
            city = next((s for s in maps._region_parts(region) if s.endswith("市")), "")
        else:
            center = (lat, lon, coord_type)
            region, city = await _area(client, *center)
        sound = _sound(target.name)
        full = "".join(sound)
        initials = target.initials or acronym(target.name)

        def rank(row):
            name = str(row["name"]).strip()
            pronunciation = _sound(name)
            return (name == target.name, pronunciation == sound,
                    SequenceMatcher(None, full, "".join(pronunciation)).ratio())

        # County-level POI search and city-level suggestion have different
        # coverage. Echoing a multi-level pinyin string loses village matches.
        terms = list(dict.fromkeys(w for w in [target.name, full, target.town + target.name] if w))
        requests = [_find(client, maps._region_parts(region)[-1], word) for word in terms]
        if initials:
            requests.append(_find(client, city or maps._region_parts(region)[-1], initials,
                                  suggestion=True, center=center))
        batches = await asyncio.gather(*requests, return_exceptions=True)
        if not any(isinstance(batch, list) for batch in batches):
            raise ServiceError("百度地图地名检索不可用，尚未发送导航")
        rows = [r for batch in batches if isinstance(batch, list) for r in batch]
        missing = {}
        places = _candidates(rows, target, region, city, missing_town=missing)
        if missing and not any(p["name"] == target.name for p in places):
            # Only enrich plausible, deduplicated rows that already passed
            # district, spelling and place-type checks. Never drop the town.
            ranked = sorted(missing.values(), key=rank, reverse=True)
            verified = await asyncio.gather(*(_verify_town(client, row, region, city)
                                              for row in ranked[:5]), return_exceptions=True)
            places = _candidates(rows + verified, target, region, city)
    places.sort(key=rank, reverse=True)
    exact = [p for p in places if p["name"] == target.name]
    matches = exact or [p for p in places if sound and _sound(p["name"]) == sound]
    proof = "name" if exact else "pinyin" if matches else "similar"
    checked = False
    if target.initials:
        matches = matches or places
        proof = "spoken_initials"
    elif not exact and places and place_audio.current_clip.get():
        # A second hearing supplies only pronunciation evidence. It cannot
        # change mode, infer consent or invent a new stop or coordinates.
        checked = True
        heard = _sound(await place_audio.recheck([p["name"] for p in places[:5]]))
        if heard:
            hits = [p for p in places if _contains(heard, _sound(p["name"]))]
            # A shorter place can be the tail of a longer one.
            longest = max((len(_sound(p["name"])) for p in hits), default=0)
            matches = [p for p in hits if len(_sound(p["name"])) == longest and
                       (len(sound) <= longest or p["name"] == target.name)]
            proof = "audio" if matches else "similar"
    chosen = matches or places
    # Returning alternatives is useful even if no single point is safe to send.
    confirmed = len(matches) == 1 and not target.scope_unverified
    if target.scope_unverified:
        proof = "unverified_context"
    logger.info("locality origin=%s town=%s sources=%d candidates=%d recheck=%s evidence=%s unique=%s",
                "explicit" if target.region else "realtime", bool(target.town),
                sum(isinstance(x, list) for x in batches), len(places), checked, proof, confirmed)
    return dict(ok=True, status=0, coordinate_system="gcj02ll", search_mode="locality", region=region,
                locality_evidence=proof, locality_confirmed=confirmed, pois=chosen)
