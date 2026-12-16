from fastapi import APIRouter, Body, HTTPException
from app.core.config import get_masked_config, update_env
from app.core.log_bus import log_bus

router = APIRouter(tags=["config"])


@router.get("/config")
async def read_config():
    return get_masked_config()


@router.post("/config")
async def write_config(payload: dict = Body(...)):
    try:
        update_env(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await log_bus.emit("INFO", "CONFIG", "网页端配置已保存并热更新生效")
    return {"ok": True, "message": "配置已保存并热更新"}
