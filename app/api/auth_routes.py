import hmac
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Body, HTTPException, Request, Response

from app.core.security import (
    COOKIE_NAME, SESSION_SECONDS, get_access_token, make_session, same_origin, valid_session,
)

router = APIRouter(tags=["auth"])
_attempts = defaultdict(deque)


@router.get("/auth/status")
async def status(request: Request):
    return {"authenticated": valid_session(request.cookies.get(COOKIE_NAME, ""))}


@router.post("/auth/login")
async def login(request: Request, response: Response, payload: dict = Body(...)):
    if not same_origin(request):
        raise HTTPException(status_code=403, detail="仅允许同源访问")
    address = request.client.host if request.client else "local"
    now = time.monotonic()
    attempts = _attempts[address]
    while attempts and now - attempts[0] >= 60:
        attempts.popleft()
    if len(attempts) >= 5:
        raise HTTPException(status_code=429, detail="尝试次数过多，请一分钟后重试")
    token = payload.get("token", "")
    if not isinstance(token, str) or not hmac.compare_digest(token.encode(), get_access_token().encode()):
        attempts.append(now)
        raise HTTPException(status_code=401, detail="访问码不正确")
    attempts.clear()
    response.set_cookie(
        COOKIE_NAME, make_session(), max_age=SESSION_SECONDS, httponly=True,
        secure=request.url.scheme == "https", samesite="strict", path="/",
    )
    return {"ok": True}


@router.post("/auth/logout")
async def logout(request: Request, response: Response):
    if not same_origin(request):
        raise HTTPException(status_code=403, detail="仅允许同源访问")
    from app.services import live_memory, navigation_session, trip_planner
    context = live_memory.forget(request.cookies.get(COOKIE_NAME))
    if context:
        navigation_session.forget(context)
        trip_planner.discard_trip(context)
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}
