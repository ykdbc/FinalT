from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import math
import re
import ssl
import time
from urllib.parse import quote, unquote, urlsplit

import httpx

from app.core.config import get_setting, update_env
from app.services.errors import ServiceError, connection_error, json_response

# Only one worker exchanges a particular refresh token at a time. Tesla rotates it.
_refresh_lock: asyncio.Lock | None = None
_partner_lock: asyncio.Lock | None = None
_partner_cache: dict[str, tuple[str, float]] = {}
_live_rest = ContextVar("tesla_live_rest", default=None)
early_read = ContextVar("tesla_early_read", default=False)


@dataclass
class _NavigationAttempt:
    # Only positive evidence may change an unconfirmed command into a rejection.
    failure_kind: str = "unknown"
    http_status: int | None = None

    def received(self, status: int) -> None:
        self.http_status = status
        # 408, 499 and nonstandard gateway statuses do not prove rejection.
        if status in {400, 401, 402, 403, 404, 405, 406, 409, 410, 411, 412,
                      413, 414, 415, 416, 417, 421, 422, 423, 424, 425, 426,
                      428, 429, 431, 451}:
            self.failure_kind = "rejected"


_navigation_attempt = ContextVar("tesla_navigation_attempt", default=None)
navigation_progress = ContextVar("tesla_navigation_progress", default=None)
navigation_owner = ContextVar("tesla_navigation_owner", default=None)
WAKE_TIMEOUT_S = 25.0
WAKE_POLL_S = 2.0
_wake_task: asyncio.Task | None = None
_wake_online_until: float = 0.0
wake_notifier = ContextVar("tesla_wake_notifier", default=None)
wake_stats = ContextVar("tesla_wake_stats", default=None)


def _check_navigation_owner(attempt):
    owner = navigation_owner.get()
    if owner is not None and not owner():
        attempt.failure_kind, attempt.http_status = "not_sent", None
        raise ServiceError("语音连接已切换，后续站点未发送")


@asynccontextmanager
async def live_rest_session():
    """Reuse TLS connections within this call only. Auth stays per request."""
    async with httpx.AsyncClient(timeout=15, limits=httpx.Limits(
            max_connections=4, max_keepalive_connections=2, keepalive_expiry=45)) as client:
        handle = _live_rest.set(client)
        try:
            yield
        finally:
            _live_rest.reset(handle)


@asynccontextmanager
async def _transport_client(proxy, options):
    shared = _live_rest.get()
    if shared is not None and not proxy:
        yield shared
    else:
        # Keep the signing proxy's private trust root out of the Fleet pool.
        async with httpx.AsyncClient(**options) as client:
            yield client

DEFAULT_AUTH_URL = "https://fleet-auth.prd.vn.cloud.tesla.com/oauth2/v3/token"
DEFAULT_API_URL = "https://fleet-api.prd.cn.vn.cloud.tesla.cn"
# Tesla still exposes GPS navigation through Fleet REST. The official command
# proxy does not implement this command; no other command may bypass signing.
REST_COMMAND_PATHS = frozenset({"command/navigation_gps_request"})
FORBIDDEN_ACTIONS = frozenset({
    "erase_user_data", "clear_pin_to_drive_admin", "set_pin_to_drive",
    "reset_pin_to_drive_pin", "reset_valet_pin", "speed_limit_clear_pin",
    "speed_limit_clear_pin_admin", "parental_controls_clear_pin_admin",
    "set_valet_mode", "speed_limit_activate", "parental_controls_activate",
    "signed_command", "fleet_telemetry_config_jws",
})


def _check_allowed_path(path: str) -> None:
    # Repeat decoding prevents an encoded forbidden command from bypassing this
    # last transport boundary. Existing-PIN verification is intentionally allowed.
    decoded = path
    for _ in range(3):
        decoded = unquote(decoded)
    segments = set(urlsplit(decoded).path.split("/"))
    if segments & FORBIDDEN_ACTIONS:
        raise ServiceError("此 Tesla 操作未接入：删除用户数据、创建或修改 PIN、原始签名输送接口均不可调用")
    if "remote_boombox" in segments:
        raise ServiceError("Tesla 官方命令代理尚不支持 remote_boombox，不能执行此命令")


class TeslaAPIError(ServiceError):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


async def _refresh_access_token(expired_token: str) -> str:
    global _refresh_lock
    if _refresh_lock is None:
        _refresh_lock = asyncio.Lock()
    async with _refresh_lock:
        current = get_setting("TESLA_ACCESS_TOKEN")
        if current and current != expired_token:
            return current
        client_id = get_setting("TESLA_CLIENT_ID")
        refresh_token = get_setting("TESLA_REFRESH_TOKEN")
        if not client_id or not refresh_token:
            raise ServiceError("Tesla 访问令牌失效，请配置 Client ID 和 Refresh Token，或更新 Access Token")
        auth_url = get_setting("TESLA_AUTH_URL", DEFAULT_AUTH_URL) or DEFAULT_AUTH_URL
        if not auth_url.startswith("https://"):
            raise ServiceError("Tesla 令牌刷新地址必须使用 HTTPS")
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(auth_url, data={
                    "grant_type": "refresh_token",
                    "client_id": client_id,
                    "refresh_token": refresh_token,
                })
        except httpx.RequestError as exc:
            raise connection_error("Tesla 令牌刷新") from exc
        data = json_response(resp, "Tesla 令牌刷新")
        if not isinstance(data, dict) or data.get("error"):
            raise ServiceError("Tesla 令牌刷新被拒绝，请重新授权")
        access = data.get("access_token")
        rotated_refresh = data.get("refresh_token")
        if not isinstance(access, str) or not access or not isinstance(rotated_refresh, str) or not rotated_refresh:
            raise ServiceError("Tesla 令牌刷新响应缺少访问令牌或轮换刷新令牌")
        # Persist both together, before allowing another request to refresh again.
        try:
            update_env({"TESLA_ACCESS_TOKEN": access, "TESLA_REFRESH_TOKEN": rotated_refresh})
        except OSError as exc:
            raise ServiceError("Tesla 新令牌无法保存，请检查配置文件写入权限") from exc
        return access


def _partner_key(client_id, client_secret, audience, scope):
    return hashlib.sha256((client_id + "\0" + client_secret + "\0" + audience + "\0" + scope).encode()).hexdigest()


def current_partner_grant(scopes):
    """Return only a still-valid grant belonging to the current client and region."""
    key = _partner_key(get_setting("TESLA_CLIENT_ID"), get_setting("TESLA_CLIENT_SECRET"),
                       get_setting("TESLA_API_URL", DEFAULT_API_URL).rstrip("/"), " ".join(sorted(set(scopes))))
    cached = _partner_cache.get(key)
    return cached[0] if cached and cached[1] > time.monotonic() else ""


async def _partner_token(*, force: bool = False, scopes: tuple[str, ...] = ()) -> str:
    """Partner endpoints need client credentials, never an owner's user token."""
    global _partner_lock
    if _partner_lock is None:
        _partner_lock = asyncio.Lock()
    client_id, client_secret = get_setting("TESLA_CLIENT_ID"), get_setting("TESLA_CLIENT_SECRET")
    audience = get_setting("TESLA_API_URL", DEFAULT_API_URL).rstrip("/")
    if not client_id or not client_secret:
        raise ServiceError("Tesla 伙伴接口需要配置 Client ID 和 Client Secret")
    auth_url = get_setting("TESLA_AUTH_URL", DEFAULT_AUTH_URL) or DEFAULT_AUTH_URL
    if not auth_url.startswith("https://") or not audience.startswith("https://"):
        raise ServiceError("Tesla 伙伴令牌地址和 API audience 必须使用 HTTPS")
    scope = " ".join(sorted(set(scopes)))
    cache_key = _partner_key(client_id, client_secret, audience, scope)
    async with _partner_lock:
        cached = _partner_cache.get(cache_key)
        if not force and cached and cached[1] > time.monotonic():
            return cached[0]
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                credentials = {"grant_type": "client_credentials", "client_id": client_id,
                               "client_secret": client_secret, "audience": audience}
                if scope:
                    credentials["scope"] = scope
                resp = await client.post(auth_url, data=credentials)
        except httpx.RequestError as exc:
            raise connection_error("Tesla 伙伴令牌") from exc
        data = json_response(resp, "Tesla 伙伴令牌")
        token = data.get("access_token") if isinstance(data, dict) else None
        expires = data.get("expires_in", 0) if isinstance(data, dict) else 0
        if not token or not isinstance(token, str) or data.get("error"):
            raise ServiceError("Tesla 伙伴令牌申请失败，请检查应用凭证及区域注册状态")
        lifetime = float(expires) if isinstance(expires, (int, float)) and not isinstance(expires, bool) else 0
        lifetime = lifetime if math.isfinite(lifetime) else 0
        _partner_cache[cache_key] = (token, time.monotonic() + max(0, lifetime - 60))
        return token


async def _do_wake_and_wait(*, timeout: float = WAKE_TIMEOUT_S, poll_interval: float = WAKE_POLL_S) -> bool:
    global _wake_online_until
    vin = get_setting("TESLA_VIN")
    if not vin:
        return False
    deadline = time.monotonic() + timeout
    wake_path = f"/api/1/vehicles/{quote(vin, safe='')}/wake_up"
    state_path = f"/api/1/vehicles/{quote(vin, safe='')}"
    while True:
        try:
            data = await request_endpoint("POST", wake_path, {}, transport="rest", mutation=True, auto_wake=False)
            resp = data.get("response") if isinstance(data, dict) else None
            if isinstance(resp, dict) and resp.get("state") == "online":
                _wake_online_until = time.monotonic() + 15.0
                return True
        except TeslaAPIError as exc:
            if exc.status_code not in {408, 429, 500, 502, 503, 504}:
                return False
        except ServiceError:
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(poll_interval, remaining))
        try:
            data = await request_endpoint("GET", state_path, transport="rest", mutation=False, auto_wake=False)
            resp = data.get("response") if isinstance(data, dict) else None
            if isinstance(resp, dict) and resp.get("state") == "online":
                _wake_online_until = time.monotonic() + 15.0
                return True
        except TeslaAPIError as exc:
            if exc.status_code not in {408, 429, 500, 502, 503, 504}:
                return False
        except ServiceError:
            return False
        if time.monotonic() >= deadline:
            return False


async def wake_and_wait(*, timeout: float = WAKE_TIMEOUT_S, poll_interval: float = WAKE_POLL_S) -> bool:
    """Coalesce concurrent wake-up requests and wait until the vehicle is online."""
    global _wake_task
    if time.monotonic() < _wake_online_until:
        return True
    notifier = wake_notifier.get()
    if callable(notifier):
        try:
            res = notifier()
            if asyncio.iscoroutine(res):
                await res
        except Exception:
            pass
    t0 = time.monotonic()
    stats = wake_stats.get()
    try:
        if _wake_task is not None and not _wake_task.done():
            return await asyncio.shield(_wake_task)
        task = asyncio.create_task(_do_wake_and_wait(timeout=timeout, poll_interval=poll_interval))
        _wake_task = task
        try:
            return await task
        finally:
            if _wake_task is task:
                _wake_task = None
    finally:
        if isinstance(stats, dict):
            stats["ms"] = stats.get("ms", 0) + round((time.monotonic() - t0) * 1000)
            stats["count"] = stats.get("count", 0) + 1


async def request_endpoint(method: str, path: str, payload: dict | None = None,
                           *, params: dict | None = None, transport: str = "rest",
                           mutation: bool = False, token_type: str = "user",
                           response_format: str = "json", allow_empty_response: bool = False,
                           partner_scopes: tuple[str, ...] = (), expected_http_status: int | None = None,
                           auto_wake: bool = True) -> dict:
    """Authenticated transport for catalog-owned paths, including read-only POSTs.

    Callers select a transport from a reviewed registry; HTTP POST alone does not
    mean that a request belongs on the vehicle command signing proxy.
    """
    attempt = _navigation_attempt.get()
    if attempt is not None:
        attempt.failure_kind = "not_sent"
    if early_read.get() and (method != "GET" or mutation or transport != "rest" or token_type != "user"):
        raise ServiceError("提前查询仅允许车辆只读请求")
    if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
        raise ServiceError("Tesla 接口使用了不允许的 HTTP 方法")
    if not path.startswith("/api/1/") or urlsplit(path).netloc or "#" in path:
        raise ServiceError("Tesla 接口路径无效")
    _check_allowed_path(path)
    if transport not in {"rest", "command_proxy"}:
        raise ServiceError("Tesla 接口传输方式无效")
    if token_type not in {"user", "partner", "charging_client"}:
        raise ServiceError("Tesla 接口授权类型无效")
    if response_format not in {"json", "pdf"}:
        raise ServiceError("Tesla 接口响应格式无效")
    uses_proxy = transport != "rest"
    client_options = {"timeout": 15}
    if not uses_proxy:
        base_url = get_setting("TESLA_API_URL", DEFAULT_API_URL).rstrip("/")
    else:
        base_url = get_setting("TESLA_PROXY_URL").rstrip("/")
        if not base_url:
            raise ServiceError("尚未配置 Tesla 命令签名代理 TESLA_PROXY_URL；请先完成代理部署和车辆应用公钥配对")
        ca_cert = get_setting("TESLA_PROXY_CA_CERT")
        if urlsplit(base_url).scheme == "https" and ca_cert:
            try:
                client_options["verify"] = ssl.create_default_context(cafile=ca_cert)
            except (OSError, ssl.SSLError) as exc:
                raise ServiceError("Tesla 命令代理 CA 证书无法加载，请检查 TESLA_PROXY_CA_CERT 配置") from exc
    if token_type == "charging_client":
        charging_id = get_setting("TESLA_CHARGING_CLIENT_ID")
        charging_key = get_setting("TESLA_CHARGING_CLIENT_KEY")
        if not charging_id or not charging_key:
            raise ServiceError("此充电会话接口需要 Tesla 商业车队专用 ApiClientId / ApiClientKey，普通用户 OAuth 令牌不适用")
        headers = {"ApiClientId": charging_id, "ApiClientKey": charging_key}
        token = None
    else:
        token = await _partner_token(scopes=partner_scopes) if token_type == "partner" else get_setting("TESLA_ACCESS_TOKEN")
        if not token:
            if early_read.get():
                raise TeslaAPIError("等待完整请求后再校验授权", 401)
            token = await _refresh_access_token("")
        headers = {"Authorization": f"Bearer {token}"}
    url = f"{base_url}{path}"
    try:
        async with _transport_client(uses_proxy, client_options) as client:
            kwargs = {"json": payload or {}} if payload is not None or method == "POST" else {}
            if params:
                kwargs["params"] = params
            async def send(request_headers):
                if attempt is not None:
                    _check_navigation_owner(attempt)
                    attempt.failure_kind, attempt.http_status = "unknown", None
                response = await client.request(method, url, headers=request_headers, **kwargs)
                if attempt is not None:
                    attempt.received(response.status_code)
                return response

            resp = await send(headers)
            # 401 is an explicit authentication rejection; no command was accepted.
            if resp.status_code == 401 and token_type != "charging_client" and not early_read.get():
                token = await _partner_token(force=True, scopes=partner_scopes) if token_type == "partner" else await _refresh_access_token(token)
                headers = {"Authorization": f"Bearer {token}"}
                resp = await send(headers)
            # 408 means the vehicle is asleep: wake it automatically, wait until
            # online, and retry once so the user gets real-time data/results directly.
            if (resp.status_code == 408 and auto_wake and token_type == "user"
                    and not early_read.get() and "/wake_up" not in path
                    and "vehicle_data_cached" not in path and get_setting("TESLA_VIN")):
                if await wake_and_wait():
                    resp = await send(headers)
            # Transient 500/502/503 on non-navigation vehicle commands: retry once after 1s.
            if (resp.status_code in {500, 502, 503} and attempt is None
                    and "/command/" in path and not early_read.get()):
                await asyncio.sleep(1.0)
                resp = await send(headers)
    except httpx.RequestError as exc:
        raise connection_error("Tesla", command=mutation) from exc
    if not resp.is_success:
        message = f"Tesla 请求失败 (HTTP {resp.status_code})"
        if resp.status_code == 408:
            message = "已尝试唤醒车辆但仍未在线 (HTTP 408)，请确认车辆网络信号正常"
        raise TeslaAPIError(message, resp.status_code)
    if expected_http_status is not None and resp.status_code != expected_http_status:
        raise ServiceError(f"Tesla 未返回文档规定的 HTTP {expected_http_status} 成功状态，不能确认操作结果")
    if response_format == "pdf":
        content = resp.content
        if "application/pdf" not in resp.headers.get("content-type", "").lower() or not content.startswith(b"%PDF-"):
            raise ServiceError("Tesla 未返回有效的 PDF 账单")
        return {"response": {"format": "pdf", "content_type": "application/pdf", "byte_length": len(content),
                              "sha256": hashlib.sha256(content).hexdigest()}, "_document_bytes": content}
    if allow_empty_response and not resp.content.strip():
        return {"response": None, "empty_response": True, "http_status": resp.status_code}
    data = json_response(resp, "Tesla")
    if not isinstance(data, dict) or data.get("error"):
        if attempt is not None and isinstance(data, dict) and data.get("error"):
            attempt.failure_kind = "rejected"
        raise ServiceError("Tesla 接口返回业务错误")
    return data


async def _request(method: str, path: str, payload: dict | None = None) -> dict:
    vin = get_setting("TESLA_VIN")
    if not vin:
        attempt = _navigation_attempt.get()
        if attempt is not None:
            attempt.failure_kind = "not_sent"
        raise ServiceError("请先配置 TESLA_VIN（点右上角「接口与密钥配置」→「连接 Tesla 账号」即可自动绑定车辆）")
    transport = "rest" if method == "GET" or (method == "POST" and path in REST_COMMAND_PATHS) else "command_proxy"
    return await request_endpoint(method, f"/api/1/vehicles/{quote(vin, safe='')}/{path}", payload,
                                  transport=transport, mutation=method != "GET")


async def call_command(command: str, payload: dict | None = None) -> dict:
    if not isinstance(command, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", command):
        raise ServiceError("Tesla 命令名称无效")
    _check_allowed_path("/api/1/command/" + command)
    if command == "remote_boombox":
        raise ServiceError("Tesla 官方命令代理尚不支持 remote_boombox，无法发送放屁音或寻车音")
    if command == "set_bioweapon_mode":
        # A direct user request is a manual override. The official proxy requires
        # this boolean even when the mode is being turned off.
        payload = {"manual_override": True, **(payload or {})}
    data = await _request("POST", f"command/{command}", payload)
    response = data.get("response")
    if not isinstance(response, dict) or response.get("result") is not True:
        attempt = _navigation_attempt.get()
        if attempt is not None and isinstance(response, dict) and response.get("result") is False:
            attempt.failure_kind = "rejected"
        reason = response.get("reason") if isinstance(response, dict) else None
        raise ServiceError(f"Tesla 未确认命令成功：{str(reason)[:200] if reason else '响应缺少成功结果'}")
    return {"ok": True, "response": response}


async def get_data(path: str) -> dict:
    data = await _request("GET", path)
    response = data.get("response")
    if not isinstance(response, dict):
        raise ServiceError("Tesla 查询响应缺少有效数据")
    return response


async def get_climate_state() -> dict:
    data = await get_data("vehicle_data?endpoints=climate_state")
    climate = data.get("climate_state")
    if not isinstance(climate, dict) or not climate:
        raise ServiceError("Tesla 未返回有效的空调状态，请检查车辆在线状态及授权范围")
    # Preserve unknown/missing values; never invent a temperature or HVAC state.
    return {"data_source": "live", "climate_state": climate}


async def get_location_and_battery(*, for_baidu=False) -> dict:
    try:
        data = await get_data("vehicle_data?endpoints=location_data%3Bcharge_state")
    except TeslaAPIError as offline_error:
        if for_baidu or offline_error.status_code != 408:
            raise
        try:
            cached = await get_data("vehicle_data_cached")
        except ServiceError:
            raise offline_error from None
        charge = cached.get("charge_state")
        charge = charge if isinstance(charge, dict) else {}
        battery_level = charge.get("battery_level")
        if isinstance(battery_level, bool) or not isinstance(battery_level, (int, float)) or not 0 <= battery_level <= 100:
            raise offline_error
        updated_at = None
        timestamp = charge.get("timestamp")
        if isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool) and timestamp > 0:
            try:
                bj = timezone(timedelta(hours=8))
                updated_at = datetime.fromtimestamp(timestamp / 1000, bj).strftime("%Y-%m-%d %H:%M") + " 北京时间"
            except (OverflowError, OSError, ValueError):
                pass
        range_miles = charge.get("battery_range")
        valid_range = isinstance(range_miles, (int, float)) and not isinstance(range_miles, bool) and math.isfinite(range_miles) and range_miles >= 0
        recorded_at = f"更新时间：{updated_at}" if updated_at else "记录时间未知"
        return {
            "lat": None,
            "lon": None,
            "battery_level": battery_level,
            "battery_range_km": round(range_miles * 1.609344, 1) if valid_range else None,
            "data_source": "cached",
            "battery_updated_at": updated_at,
            "vehicle_online": False,
            "freshness_note": f"这是 Tesla 上次记录的电量（{recorded_at}），不是实时电量；车辆当前未响应，无法确认当前位置，不得使用缓存推断当前位置。",
        }
    drive = data.get("drive_state") or {}
    charge = data.get("charge_state") or {}
    if not drive and not charge:
        raise ServiceError("车辆未返回位置或电量，请检查车辆在线状态及授权范围")
    latitude, longitude = drive.get("latitude"), drive.get("longitude")
    # Only the map search needs GCJ-02. Don't change the coordinates used by
    # vehicle controls or replace one axis with a coordinate from another frame.
    native = drive.get("native_location_supported")
    if (for_baidu and (native is True or (type(native) is int and native == 1))
            and str(drive.get("native_type", "")).lower() in ("gcj", "gcj02", "gcj-02")):
        latitude, longitude = drive.get("native_latitude"), drive.get("native_longitude")
        if not all(type(n) in (int, float) and math.isfinite(n) and abs(n) <= limit
                   for n, limit in ((latitude, 90), (longitude, 180))):
            raise ServiceError("没有取得完整的车辆地图坐标")
    range_miles = charge.get("battery_range")
    return {
        "lat": latitude,
        "lon": longitude,
        "battery_level": charge.get("battery_level"),
        "battery_range_km": round(range_miles * 1.609344, 1) if isinstance(range_miles, (int, float)) else None,
        "data_source": "live",
    }


async def get_nearby_superchargers() -> dict:
    data = await get_data("nearby_charging_sites")
    sites = data.get("superchargers")
    if not isinstance(sites, list):
        raise ServiceError("Tesla 未返回有效的超充站列表")
    return {
        "superchargers": [
            {
                "name": s.get("name"),
                "available_stalls": s.get("available_stalls"),
                "total_stalls": s.get("total_stalls"),
                "distance_km": round(s["distance_miles"] * 1.609344, 1) if isinstance(s.get("distance_miles"), (int, float)) else None,
                "lat": (s.get("location") or {}).get("lat"),
                "lon": (s.get("location") or {}).get("long"),
            }
            for s in sites[:5]
        ]
    }


async def start_navigation(stops: list[dict]) -> dict:
    sent = []
    for idx, stop in enumerate(stops, start=1):
        attempt = _NavigationAttempt()
        handle = _navigation_attempt.set(attempt)
        try:
            _check_navigation_owner(attempt)
            if not isinstance(stop, dict) or "lat" not in stop or "lon" not in stop:
                attempt.failure_kind = "not_sent"
                raise ServiceError("导航站点缺少坐标")
            res = await call_command(
                "navigation_gps_request",
                {"lat": stop["lat"], "lon": stop["lon"], "order": idx},
            )
            if not isinstance(res, dict) or res.get("ok") is not True:
                raise ServiceError("Tesla 未确认导航命令成功")
        except Exception as exc:
            # Earlier destinations may already have been accepted. Do not replay.
            if isinstance(exc, TeslaAPIError) and attempt.http_status is None:
                attempt.received(exc.status_code)
            error = str(exc) if isinstance(exc, ServiceError) else "Tesla 导航请求异常，未能确认结果"
            failure = {"ok": False, "error": error, "sent": sent, "failed_order": idx,
                       "failure_kind": attempt.failure_kind}
            if attempt.http_status is not None:
                failure["http_status"] = attempt.http_status
            return failure
        finally:
            _navigation_attempt.reset(handle)
        sent.append({"order": idx, "name": stop.get("name"), "result": res})
        progress = navigation_progress.get()
        if progress:
            progress(idx)
    return {"ok": True, "sent": sent}
