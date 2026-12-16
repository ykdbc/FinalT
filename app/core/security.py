"""Local access code and signed, expiring browser sessions."""
import hashlib
import hmac
import os
import secrets
import time
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, WebSocket, WebSocketException

from app.core.config import PROJECT_ROOT, get_setting

TOKEN_PATH = PROJECT_ROOT / ".access-token"
COOKIE_NAME = "tesla_gpt_session"
SESSION_SECONDS = 12 * 60 * 60


def get_access_token() -> str:
    configured = get_setting("APP_ACCESS_TOKEN")
    if configured:
        return configured
    try:
        token = TOKEN_PATH.read_text(encoding="utf-8").strip()
        if not token:
            raise RuntimeError("访问码文件为空，请删除 .access-token 后重启")
        os.chmod(TOKEN_PATH, 0o600)
        return token
    except FileNotFoundError:
        token = secrets.token_urlsafe(24)
        try:
            fd = os.open(TOKEN_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return get_access_token()
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(token + "\n")
        return token


def make_session() -> str:
    payload = f"{int(time.time())}.{secrets.token_urlsafe(16)}"
    signature = hmac.new(get_access_token().encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def valid_session(value: str) -> bool:
    try:
        issued, nonce, signature = value.split(".")
        age = time.time() - int(issued)
        if not nonce or age < 0 or age >= SESSION_SECONDS:
            return False
        expected = hmac.new(get_access_token().encode(), f"{issued}.{nonce}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)
    except (ValueError, TypeError):
        return False


def same_origin(connection) -> bool:
    origin = connection.headers.get("origin")
    if not origin:
        return True  # CLI clients still need the authenticated session.
    parsed = urlsplit(origin)
    scheme = "https" if connection.url.scheme in ("https", "wss") else "http"
    return parsed.scheme == scheme and parsed.netloc == connection.headers.get("host")


async def require_http_auth(request: Request):
    if not same_origin(request):
        raise HTTPException(status_code=403, detail="仅允许同源访问")
    if not valid_session(request.cookies.get(COOKIE_NAME, "")):
        raise HTTPException(status_code=401, detail="请先输入启动终端显示的访问码")


async def require_ws_auth(websocket: WebSocket):
    if not same_origin(websocket):
        raise WebSocketException(code=4403, reason="仅允许同源访问")
    if not valid_session(websocket.cookies.get(COOKIE_NAME, "")):
        raise WebSocketException(code=4401, reason="请先登录")
