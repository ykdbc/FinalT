"""Service failures with messages that are safe to pass to logs and the model."""
from __future__ import annotations

import httpx


class ServiceError(RuntimeError):
    pass


class SearchSuperseded(ServiceError):
    """Search succeeded but the requesting turn is no longer current."""


def json_response(resp: httpx.Response, provider: str):
    if not resp.is_success:
        raise ServiceError(f"{provider} 请求失败 (HTTP {resp.status_code})")
    try:
        return resp.json()
    except ValueError as exc:
        raise ServiceError(f"{provider} 返回了无效 JSON") from exc


def connection_error(provider: str, command: bool = False) -> ServiceError:
    suffix = "；执行结果未知，请先查询实际状态，不要直接重复操作" if command else ""
    return ServiceError(f"{provider} 连接失败或请求超时{suffix}")
