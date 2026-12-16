"""Single-owner Tesla China authorization, initiated from the private console."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from app.core.config import get_setting, update_env
from app.core.security import require_http_auth

router = APIRouter(tags=["tesla-auth"])
AUTHORIZE_URL = "https://auth.tesla.cn/oauth2/v3/authorize"
TOKEN_URL = "https://auth.tesla.cn/oauth2/v3/token"
MANAGEMENT_URL = "https://auth.tesla.cn/user/revoke/consent"
AUDIENCE = "https://fleet-api.prd.cn.vn.cloud.tesla.cn"
DEFAULT_SCOPES = (
    "openid offline_access user_data vehicle_device_data vehicle_location "
    "vehicle_cmds vehicle_charging_cmds energy_device_data energy_cmds"
)
CALLBACK_PATH = "/auth/tesla/callback"
RETURN_PATH = "/auth/tesla/return"
OAUTH_COOKIE = "tesla_gpt_oauth"
FLOW_SECONDS = 5 * 60


@dataclass
class PendingFlow:
    expires: float
    verifier_hash: str
    configuration_hash: str
    redirect_uri: str


# Deploy one application worker. A restart deliberately invalidates pending flows.
_pending: dict[str, PendingFlow] = {}


def _prune() -> None:
    now = time.monotonic()
    for state, flow in list(_pending.items()):
        if flow.expires <= now:
            _pending.pop(state, None)


def _fingerprint(client_id: str, client_secret: str, redirect_uri: str) -> str:
    return hashlib.sha256("\0".join((client_id, client_secret, redirect_uri)).encode()).hexdigest()


def _redirect_uri(request: Request) -> str:
    redirect_uri = get_setting("TESLA_REDIRECT_URI")
    if not redirect_uri:
        raise HTTPException(503, "请先配置 TESLA_REDIRECT_URI，并在 Tesla 开发者后台登记同一回调地址")
    try:
        parsed = urlsplit(redirect_uri)
    except ValueError:
        raise HTTPException(503, "Tesla 回调地址格式无效，请检查 TESLA_REDIRECT_URI") from None
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
        or parsed.path != CALLBACK_PATH or parsed.query or parsed.fragment
        or parsed.netloc != request.headers.get("host") or request.url.scheme != "https"
    ):
        raise HTTPException(503, "Tesla 回调地址必须是当前网站的 HTTPS 地址，路径为 /auth/tesla/callback")
    return redirect_uri


def _configuration(request: Request) -> tuple[str, str, str]:
    client_id = get_setting("TESLA_CLIENT_ID")
    client_secret = get_setting("TESLA_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise HTTPException(503, "Tesla 应用尚未配置：请先保存开发者后台提供的 Client ID 和 Client Secret")
    return client_id, client_secret, _redirect_uri(request)


def _page(message: str, status_code: int = 200, *, clear_oauth_cookie: bool = True) -> HTMLResponse:
    # Messages are fixed server text. Never echo OAuth query values or upstream bodies.
    response = HTMLResponse(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>Tesla 授权</title><h1>Tesla 授权</h1><p>{message}</p>'
        '<p><a href="/">返回控制台</a></p></html>',
        status_code=status_code,
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            "X-Content-Type-Options": "nosniff",
        },
    )
    if clear_oauth_cookie:
        response.delete_cookie(OAUTH_COOKIE, path=CALLBACK_PATH, secure=True, httponly=True, samesite="lax")
    return response


@router.post("/auth/tesla/manage", dependencies=[Depends(require_http_auth)])
async def manage(request: Request):
    client_id = get_setting("TESLA_CLIENT_ID")
    if not client_id:
        raise HTTPException(503, "Tesla 应用尚未配置：请先保存开发者后台提供的 Client ID")
    redirect = urlsplit(_redirect_uri(request))
    return_url = redirect._replace(path=RETURN_PATH, query="", fragment="").geturl()
    management_url = MANAGEMENT_URL + "?" + urlencode({
        "revoke_client_id": client_id, "back_url": return_url,
    })
    return JSONResponse({"management_url": management_url}, headers={"Cache-Control": "no-store"})


@router.get(RETURN_PATH)
async def authorization_return():
    # Visiting this page proves neither a permission change nor revocation.
    return _page(
        "你已返回 Tesla 授权管理入口。权限是否变更，请以 Tesla 页面显示为准。"
        "如已撤销授权，需要返回控制台重新连接 Tesla 账号，才能继续使用车辆功能。",
        clear_oauth_cookie=False,
    )


@router.post("/auth/tesla/start", dependencies=[Depends(require_http_auth)])
async def start(request: Request):
    client_id, client_secret, redirect_uri = _configuration(request)
    _prune()
    if len(_pending) >= 128:
        raise HTTPException(429, "待完成的 Tesla 授权过多，请稍后重试")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    _pending[state] = PendingFlow(
        expires=time.monotonic() + FLOW_SECONDS,
        verifier_hash=hashlib.sha256(verifier.encode()).hexdigest(),
        configuration_hash=_fingerprint(client_id, client_secret, redirect_uri),
        redirect_uri=redirect_uri,
    )
    scopes = get_setting("TESLA_OAUTH_SCOPES", DEFAULT_SCOPES).split()
    scopes = list(dict.fromkeys(["openid", "offline_access", *scopes]))
    authorization_url = AUTHORIZE_URL + "?" + urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
        "scope": " ".join(scopes), "state": state, "locale": "zh-CN",
    })
    response = JSONResponse({"authorization_url": authorization_url}, headers={"Cache-Control": "no-store"})
    response.set_cookie(
        OAUTH_COOKIE, verifier, max_age=FLOW_SECONDS, path=CALLBACK_PATH,
        httponly=True, secure=True, samesite="lax",
    )
    return response


@router.get(CALLBACK_PATH)
async def callback(request: Request):
    # A direct visit is useful when verifying deployment before app approval.
    if not request.query_params:
        return _page("授权回调地址已就绪。请先返回控制台，保存 Tesla 应用凭据，再点击「连接 Tesla 账号」。")
    _prune()
    states = request.query_params.getlist("state")
    codes = request.query_params.getlist("code")
    errors = request.query_params.getlist("error")
    state = states[0] if len(states) == 1 else ""
    flow = _pending.get(state) if len(state) <= 128 else None
    verifier = request.cookies.get(OAUTH_COOKIE, "")
    if (
        not flow or not verifier or len(verifier) > 128
        or not hmac.compare_digest(hashlib.sha256(verifier.encode()).hexdigest(), flow.verifier_hash)
    ):
        return _page("授权校验失败或已超过 5 分钟，请返回控制台重新发起授权。", 400)
    # Consume before the first await: callback reloads cannot exchange a code twice.
    _pending.pop(state, None)
    if errors:
        return _page("Tesla 授权未完成或已被取消，请返回控制台重试。", 400)
    if len(codes) != 1 or not codes[0] or len(codes[0]) > 4096:
        return _page("Tesla 未返回有效授权码，请返回控制台重新授权。", 400)
    try:
        client_id, client_secret, redirect_uri = _configuration(request)
    except HTTPException:
        return _page("应用配置已变更或不完整，请返回控制台保存配置后重新授权。", 503)
    if not hmac.compare_digest(_fingerprint(client_id, client_secret, redirect_uri), flow.configuration_hash):
        return _page("应用配置已变更，请返回控制台重新发起授权。", 400)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            token_response = await client.post(TOKEN_URL, data={
                "grant_type": "authorization_code", "client_id": client_id,
                "client_secret": client_secret, "code": codes[0],
                "audience": AUDIENCE, "redirect_uri": flow.redirect_uri,
            })
    except httpx.RequestError:
        return _page("无法连接 Tesla 授权服务，请稍后重新发起授权。", 502)
    try:
        data = token_response.json()
    except ValueError:
        data = None
    if token_response.status_code != 200 or not isinstance(data, dict) or data.get("error"):
        return _page("Tesla 拒绝了令牌交换，请检查应用审核状态、凭据和回调地址后重新授权。", 502)
    access, refresh = data.get("access_token"), data.get("refresh_token")
    if not all(isinstance(value, str) and value and len(value) <= 65536 and not any(c in value for c in "\r\n\0") for value in (access, refresh)):
        return _page("Tesla 返回的令牌不完整，请确认已允许 offline_access 范围后重新授权。", 502)
    try:
        update_env({"TESLA_ACCESS_TOKEN": access, "TESLA_REFRESH_TOKEN": refresh, "TESLA_AUTH_URL": TOKEN_URL})
    except (OSError, ValueError):
        return _page("授权令牌无法保存，请检查服务器配置文件的写入权限后重新授权。", 500)
    return _page("Tesla 账号授权已保存。返回控制台后可继续配置车辆 VIN、应用公钥配对和命令签名代理。")
