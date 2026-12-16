from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from app.api import auth_routes, config_routes, live_ws, log_ws, tesla_documents, tesla_oauth, voice_ws
from app.core.config import PROJECT_ROOT, get_setting
from app.core.security import get_access_token, require_http_auth, require_ws_auth


@asynccontextmanager
async def lifespan(app):
    access_token = get_access_token()
    if get_setting("APP_PRINT_ACCESS_TOKEN", "1").lower() in ("1", "true", "yes"):
        print(f"\nTesla GPT 访问码：{access_token}\n仅在自己的浏览器中输入此码。\n", flush=True)
    yield


app = FastAPI(title="Tesla GPT Live Assistant", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

app.include_router(auth_routes.router, prefix="/api")
app.include_router(tesla_oauth.router)
app.include_router(config_routes.router, prefix="/api", dependencies=[Depends(require_http_auth)])
app.include_router(tesla_documents.router, prefix="/api", dependencies=[Depends(require_http_auth)])
app.include_router(voice_ws.router, dependencies=[Depends(require_ws_auth)])
app.include_router(live_ws.router, dependencies=[Depends(require_ws_auth)])
app.include_router(log_ws.router, dependencies=[Depends(require_ws_auth)])


@app.get("/vendor/jindou-v1.wasm", include_in_schema=False)
async def wake_runtime():
    # Serve the immutable WASM in its compressed form, with native browser
    # decompression and streaming compilation on the worker thread.
    return FileResponse(PROJECT_ROOT / "web/vendor/jindou-v1.wasm.gz",
                        media_type="application/wasm", headers={
                            "Content-Encoding": "gzip",
                            "Cache-Control": "public, max-age=31536000, immutable",
                        })


# 静态托管前端页面（放在 API 与 WebSocket 路由之后）
app.mount("/", StaticFiles(directory=str(PROJECT_ROOT / "web"), html=True), name="web")
