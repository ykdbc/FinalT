"""Optional PostgreSQL cache of explicitly selected, non-identifying static data.

Integration (after Fleet validation, never around confirmation/control):

    return await cached_query(endpoint, prepared_args,
        lambda: _execute_validated(endpoint, prepared_args),
        grant=lambda: actual_grant_fingerprint(), account=lambda: account_scope(),
        request_intent=request_intent)

``vehicle_specs`` is mixed static/dynamic: its complete query ALWAYS bypasses
this cache. Only ``static_only=True`` opts into an explicitly partial sales-spec
response. Health/location/status language bypasses even that opt-in.

For the separate static-configuration feature:

    await cached_config(lambda: tesla.get_data('vehicle_data?endpoints=vehicle_config'),
        vin=vin, grant=grant_supplier, account=account_supplier)

The DSN is read on each call. Empty FLEET_CACHE_DSN means disabled and requires no
psycopg installation. No DDL, DB pool, background task or real service is started.
Only SHA256 keys/scope hashes, endpoint IDs and whitelisted static fields persist.
Credential suppliers MUST bind the actual current Tesla grant, not a fixed label
such as 'default'. Suppliers are rechecked after API I/O to prevent writing across
a credential switch. Grant/account/VIN plaintext never enters SQL parameters.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import importlib
import json
import math
import os
import re
from typing import Awaitable, Callable

SCHEMA_VERSION = 1
CONNECT_TIMEOUT = 0.35
OPERATION_TIMEOUT = 0.20
CLOSE_TIMEOUT = 0.10
MAX_PAYLOAD_BYTES = 65536
TTL_SECONDS = {"vehicle_specs": 86400, "vehicle_options": 86400, "vehicle_static_config": 86400,
               "vehicle_firmware_record": 3600}

# No health, capacity estimates, location, timestamp, ownership, user/device ID,
# token, pricing, eligibility, service, telemetry, or live setting is permitted.
CONFIG_FIELDS = frozenset({
    "car_type", "exterior_color", "wheel_type", "seat_type", "trim_badging",
    "interior_trim_type", "rear_seat_type", "roof_color", "spoiler_type",
    "rhd", "has_air_suspension", "motorized_charge_port", "sun_roof_installed",
    "third_row_seats", "performance_package", "charge_port_type",
})
SPEC_FIELDS = frozenset({
    "model", "modelName", "model_name", "modelYear", "model_year", "year",
    "trim", "trimName", "trim_name", "variant", "bodyStyle", "body_style",
    "drivetrain", "driveType", "drive_type", "exteriorColor", "exterior_color",
    "interiorColor", "interior_color", "paintColor", "paint_color", "wheelType",
    "wheel_type", "seatType", "seat_type", "roofType", "roof_type",
    "numberOfSeats", "number_of_seats", "doors", "car_type", "trim_badging",
})
# Human-written names/descriptions can contain personal data. Cache only the
# constrained product code, not arbitrary labels even inside an options object.
OPTION_FIELDS = frozenset({"code", "optionCode", "option_code"})
CONTAINERS = frozenset({"specs", "specifications", "vehicleSpecs", "vehicle_specs",
                        "configuration", "vehicle_config", "options", "optionCodes", "option_codes"})
_DYNAMIC_INTENT = re.compile(
    r"电池健康|电池衰减|电池寿命|容量|电量|续航|胎压|位置|在哪|经度|纬度|温度|空调|"
    r"充电状态|实时|当前状态|现在状态|目前状态|最新|是否|有没有|当前|现在|目前|"
    r"\b(?:battery|capacity|health|soh|location|position|latitude|longitude|temperature|"
    r"live|current|latest|now|status|charging)\b", re.I)
_SENSITIVE_TEXT = re.compile(
    r"\b[A-HJ-NPR-Z0-9]{17}\b|@|\bBearer\s|sk-[A-Za-z0-9]|"
    r"(?:https?://|password|secret|access.?token|refresh.?token|private.?key)|"
    r"(?:[+\-]?\d{1,2}\.\d+)\s*[,，]\s*(?:[+\-]?\d{1,3}\.\d+)|"
    r"(?:纬度|经度|北纬|南纬|东经|西经|latitude|longitude)|"
    r"(?:车主|姓名|电话|联系|住址|身份证|owner|customer|contact|user.?id|account.?id)|"
    r"(?<!\d)\+?\d[\d\s()-]{9,}\d(?!\d)", re.I)

_READ_SQL = """SELECT payload, fetched_at, expires_at
FROM tesla_gpt_cache.query_cache
WHERE cache_key = %s AND scope_hash = %s AND endpoint_id = %s
  AND schema_version = %s AND expires_at > clock_timestamp()
  AND octet_length(payload::text) <= 65536"""
_WRITE_SQL = """INSERT INTO tesla_gpt_cache.query_cache
    (cache_key, scope_hash, endpoint_id, schema_version, payload, fetched_at, expires_at)
VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)
ON CONFLICT (cache_key) DO UPDATE SET
    scope_hash = EXCLUDED.scope_hash, endpoint_id = EXCLUDED.endpoint_id,
    schema_version = EXCLUDED.schema_version, payload = EXCLUDED.payload,
    fetched_at = EXCLUDED.fetched_at, expires_at = EXCLUDED.expires_at
WHERE query_cache.fetched_at <= EXCLUDED.fetched_at"""


def _utcnow():
    return datetime.now(timezone.utc)


def _resolve(value):
    value = value() if callable(value) else value
    return value if isinstance(value, str) else ""


def _digest(value):
    serialized = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _identity(endpoint_id, arguments, grant, account):
    actual_grant, actual_account = _resolve(grant), _resolve(account)
    vin = arguments.get("vin")
    if not actual_grant.strip() or not actual_account.strip() or not isinstance(vin, str) or not vin.strip():
        return None
    scope = _digest({"grant": actual_grant, "account": actual_account})
    key = _digest({"version": SCHEMA_VERSION, "scope": scope, "endpoint": endpoint_id,
                   "vin": vin, "arguments": arguments})
    return key, scope


def _scalar(value):
    if type(value) is bool:
        return value
    if type(value) in (int, float) and math.isfinite(value) and abs(value) <= 9999:
        return value
    if isinstance(value, str) and 0 < len(value) <= 200 and not _SENSITIVE_TEXT.search(value):
        return value
    return None


def _project(value, fields, *, depth=0):
    if depth > 4:
        return None
    if isinstance(value, list):
        projected = [_project(item, fields, depth=depth + 1) for item in value[:128]]
        return [item for item in projected if item is not None and item != {} and item != []] or None
    if isinstance(value, dict):
        result = {}
        for key in fields | CONTAINERS:
            if key not in value:
                continue
            item = value[key]
            if key in fields:
                safe = _scalar(item)
                if key in OPTION_FIELDS and (not isinstance(safe, str) or not re.fullmatch(r"[A-Z0-9]{4,8}", safe)):
                    safe = None
            elif key in CONTAINERS:
                safe = _project(item, fields | OPTION_FIELDS, depth=depth + 1)
            else:
                continue
            if safe is not None:
                result[key] = safe
        return result or None
    # Scalar list items (e.g. optionCodes) must be product codes. Do not
    # persist free-form text in a container simply because its name is safe.
    safe = _scalar(value)
    return safe if isinstance(safe, str) and re.fullmatch(r"[A-Z0-9]{4,8}", safe) else None


def _drop_bound_secrets(value, forbidden):
    if isinstance(value, str):
        return None if any(secret and secret in value for secret in forbidden) else value
    if isinstance(value, list):
        items = [_drop_bound_secrets(item, forbidden) for item in value]
        return [item for item in items if item is not None and item != {} and item != []] or None
    if isinstance(value, dict):
        result = {key: _drop_bound_secrets(item, forbidden) for key, item in value.items()}
        return {key: item for key, item in result.items() if item is not None} or None
    return value


def project_firmware(version, stamp):
    """Only accept a numeric release version and a plausible observation time."""
    if (not isinstance(version, str) or not re.fullmatch(r"\d{4}(?:\.\d{1,4}){1,4}", version)
            or type(stamp) is not int or not 946684800000 <= stamp <= (_utcnow().timestamp() + 60) * 1000):
        return None
    return {"car_version": version, "timestamp": stamp}


def _projection(endpoint_id, response, forbidden=()):
    if not isinstance(response, dict):
        return None
    if endpoint_id == "vehicle_firmware_record":
        return project_firmware(response.get("car_version"), response.get("timestamp"))
    if endpoint_id == "vehicle_static_config":
        config = response.get("vehicle_config")
        safe = {key: _scalar(config[key]) for key in CONFIG_FIELDS if key in config} if isinstance(config, dict) else {}
        safe = {key: value for key, value in safe.items() if value is not None}
        return _drop_bound_secrets({"vehicle_config": safe}, forbidden) if safe else None
    # Generic top-level 'code'/'description' may be an error envelope. Those
    # fields are accepted only inside an explicit static container such as options.
    return _drop_bound_secrets(_project(response, SPEC_FIELDS), forbidden)


def _metadata(status, *, fetched_at=None, expires_at=None, endpoint_id=None, reason=None):
    result = {"enabled": True, "hit": status == "hit", "status": status,
              "source": "postgresql" if status == "hit" else "tesla_api",
              "fetched_at": fetched_at.isoformat() if fetched_at else None,
              "expires_at": expires_at.isoformat() if expires_at else None,
              "ttl_seconds": TTL_SECONDS.get(endpoint_id, 0)}
    if reason:
        result["reason"] = reason
    return result


def _annotate(result, status, **kwargs):
    if not isinstance(result, dict):
        return result
    return {**result, "cache": _metadata(status, **kwargs)}


def _static_result(endpoint_id, response, status, fetched_at, expires_at):
    if endpoint_id == "vehicle_firmware_record":
        return {"ok": True, "endpoint": endpoint_id, "response": deepcopy(response),
                "data_source": "postgres_cache" if status == "hit" else "tesla_api",
                "partial_response": True, "response_scope": "last_recorded_firmware",
                "message": "仅播报 Tesla 上次记录的车机版本和记录时间，无法确认当前版本。",
                "cache": _metadata(status, endpoint_id=endpoint_id, fetched_at=fetched_at, expires_at=expires_at)}
    return {"ok": True, "endpoint": endpoint_id, "response": deepcopy(response),
            "data_source": "postgres_cache" if status == "hit" else "tesla_api",
            "partial_response": True, "response_scope": "static_vehicle_config" if endpoint_id == "vehicle_static_config" else "static_vehicle_specs" if endpoint_id == "vehicle_specs" else "static_vehicle_options",
            "message": "仅包含明确白名单内的静态车辆资料；不是完整接口响应，不包含实时状态或当前电池健康估计。缓存命中时应说明资料获取时间。",
            "cache": _metadata(status, endpoint_id=endpoint_id, fetched_at=fetched_at, expires_at=expires_at)}


async def _connect(dsn):
    psycopg = importlib.import_module("psycopg")
    return await asyncio.wait_for(psycopg.AsyncConnection.connect(
        dsn, autocommit=True, connect_timeout=1,
        options="-c statement_timeout=200 -c lock_timeout=100 -c idle_in_transaction_session_timeout=1000"), CONNECT_TIMEOUT)


async def _read(connection, identity, endpoint_id):
    async def operation():
        cursor = await connection.execute(_READ_SQL, (*identity, endpoint_id, SCHEMA_VERSION))
        return await cursor.fetchone()
    return await asyncio.wait_for(operation(), OPERATION_TIMEOUT)


async def _write(connection, identity, endpoint_id, payload, fetched_at, expires_at):
    serialized = json.dumps({"response": payload}, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(serialized.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        return False
    cursor = await asyncio.wait_for(connection.execute(_WRITE_SQL, (*identity, endpoint_id, SCHEMA_VERSION,
        serialized, fetched_at, expires_at)), OPERATION_TIMEOUT)
    return getattr(cursor, "rowcount", 1) != 0


async def _close(connection):
    if connection is not None:
        try:
            await asyncio.wait_for(connection.close(), CLOSE_TIMEOUT)
        except Exception:
            pass  # Never print a driver exception or DSN.


async def cached_query(endpoint: dict, arguments: dict, load: Callable[[], Awaitable[dict]], *,
                       grant, account, request_intent: str = "", static_only: bool = False,
                       bypass: bool = False, refresh: bool = False) -> dict:
    """At most one async DB connection and one API load; API errors propagate.

    ``endpoint`` and ``arguments`` must already have passed Fleet validation.
    ``grant``/``account`` are current real authorization scopes (strings or
    zero-argument suppliers); only their hashes persist. Controls, confirmation,
    disabled endpoints and non-whitelisted queries cannot enter this cache.
    """
    dsn = os.getenv("FLEET_CACHE_DSN", "").strip()
    if not dsn:
        return await load()
    endpoint_id = endpoint.get("id")
    eligible = (endpoint_id in TTL_SECONDS and endpoint.get("category") == "query"
                and endpoint.get("method") == "GET" and not endpoint.get("requires_confirmation")
                and endpoint.get("enabled") is not False and not endpoint.get("disabled_reason")
                and endpoint.get("response_format", "json") == "json")
    reason = ("explicit_bypass" if bypass else "not_static_whitelist" if not eligible else
              "dynamic_request" if _DYNAMIC_INTENT.search(request_intent or "") else
              "mixed_dynamic_specs" if endpoint_id == "vehicle_specs" and not static_only else None)
    if reason:
        return _annotate(await load(), "bypass", endpoint_id=endpoint_id, reason=reason)
    try:
        identity = _identity(endpoint_id, arguments, grant, account)
    except Exception:
        identity = None
    if not identity:
        return _annotate(await load(), "bypass", endpoint_id=endpoint_id, reason="missing_grant_scope_or_vin")
    # Also remove current bound values if an upstream server places them inside
    # an otherwise whitelisted label/code. These plaintexts stay in RAM only.
    try:
        forbidden = tuple(value for value in (arguments.get("vin"), _resolve(grant), _resolve(account))
                          if isinstance(value, str) and len(value) >= 4)
    except Exception:
        return _annotate(await load(), "bypass", endpoint_id=endpoint_id, reason="scope_unavailable")
    connection, status = None, "refresh" if refresh else "miss"
    try:
        try:
            connection = await _connect(dsn)
            row = None if refresh else await _read(connection, identity, endpoint_id)
            if row:
                payload, fetched_at, expires_at = row
                if isinstance(payload, str) and len(payload.encode("utf-8")) <= MAX_PAYLOAD_BYTES:
                    payload = json.loads(payload)
                now = _utcnow()
                valid_times = (isinstance(fetched_at, datetime) and fetched_at.tzinfo is not None
                    and isinstance(expires_at, datetime) and expires_at.tzinfo is not None
                    and fetched_at <= now + timedelta(seconds=5) and fetched_at < expires_at
                    and now < expires_at <= fetched_at + timedelta(seconds=TTL_SECONDS[endpoint_id]))
                projected = _projection(endpoint_id, payload.get("response"), forbidden) if isinstance(payload, dict) else None
                if valid_times and projected and _identity(endpoint_id, arguments, grant, account) == identity:
                    return _static_result(endpoint_id, projected, "hit", fetched_at, expires_at)
        except Exception:
            status = "unavailable"
            await _close(connection)
            connection = None
        # Loader exceptions are deliberately outside all DB exception handling.
        # A vehicle/API failure must never fall back to expired data or retry.
        # Use the request's start, not completion, for concurrent upsert ordering:
        # an older slow request must not replace a newer request's cached data.
        fetched_at = _utcnow()
        result = await load()
        if not isinstance(result, dict) or result.get("ok") is not True or result.get("error") or result.get("empty_response") or result.get("business_status_unverified"):
            return result
        if result.get("data_source") not in (None, "tesla_api", "live"):
            return _annotate(result, "bypass", endpoint_id=endpoint_id, reason="upstream_not_live")
        projected = _projection(endpoint_id, result.get("response"), forbidden)
        if not projected:
            return _annotate(result, "bypass", endpoint_id=endpoint_id, reason="no_safe_static_fields")
        try:
            unchanged = _identity(endpoint_id, arguments, grant, account) == identity
        except Exception:
            unchanged = False
        if not unchanged:
            return _annotate(result, "bypass", endpoint_id=endpoint_id, reason="grant_or_scope_changed")
        expires_at = fetched_at + timedelta(seconds=TTL_SECONDS[endpoint_id])
        if connection is not None:
            try:
                if not await _write(connection, identity, endpoint_id, projected, fetched_at, expires_at):
                    status = "not_stored"
            except Exception:
                status = "write_failed"
        return _static_result(endpoint_id, projected, status, fetched_at, expires_at)
    finally:
        await _close(connection)


async def cached_config(load: Callable[[], Awaitable[dict]], *, vin: str, grant, account,
                        request_intent: str = "", bypass: bool = False, refresh: bool = False) -> dict:
    """Explicit static-only feature; raw vehicle_data is never persisted.

    ``load`` returns tesla.get_data('vehicle_data?endpoints=vehicle_config') or
    an equivalent successful Fleet envelope. Only CONFIG_FIELDS are returned.
    This function is NOT a cache wrapper for arbitrary vehicle_data queries.
    """
    async def configuration():
        raw = await load()
        if not isinstance(raw, dict) or raw.get("ok") is False or raw.get("error"):
            return raw
        body = raw.get("response", raw)
        config = body.get("vehicle_config") if isinstance(body, dict) else None
        projected = _projection("vehicle_static_config", {"vehicle_config": config})
        if not projected:
            return {"ok": False, "error": "Tesla 没有返回可核实的静态车辆配置"}
        return {"ok": True, "endpoint": "vehicle_static_config", "response": projected,
                "data_source": raw.get("data_source", "tesla_api"), "partial_response": True,
                "response_scope": "static_vehicle_config",
                "message": "仅返回车型、漆色、轮毂、座椅等静态配置，不含车辆实时状态。"}

    return await cached_query({"id": "vehicle_static_config", "category": "query", "method": "GET",
        "requires_confirmation": False, "enabled": True}, {"vin": vin}, configuration,
        grant=grant, account=account, request_intent=request_intent, static_only=True, bypass=bypass, refresh=refresh)
