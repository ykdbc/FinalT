from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.core.log_bus import log_bus

router = APIRouter()


@router.websocket("/ws/logs")
async def logs_stream(ws: WebSocket):
    await log_bus.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        log_bus.disconnect(ws)
