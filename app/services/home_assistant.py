from __future__ import annotations

from urllib.parse import quote

import httpx

from app.core.config import get_setting
from app.services.errors import ServiceError, connection_error, json_response


async def control_gate(action: str) -> dict:
    if action not in {"status", "open", "close"}:
        raise ServiceError("不支持的大门操作")
    ha_url = get_setting("HA_URL").rstrip("/")
    token = get_setting("HA_TOKEN")
    entity = get_setting("HA_GATE_ENTITY", "cover.back_gate")
    if not ha_url or not token or not entity:
        raise ServiceError("请先配置 Home Assistant 地址、令牌和大门实体")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            if action == "status":
                resp = await client.get(f"{ha_url}/api/states/{quote(entity, safe='')}", headers=headers)
                data = json_response(resp, "Home Assistant")
                if not isinstance(data, dict) or "state" not in data:
                    raise ServiceError("Home Assistant 未返回有效的实体状态")
                return {"ok": True, "entity": entity, "state": data["state"]}
            service = "open_cover" if action == "open" else "close_cover"
            resp = await client.post(
                f"{ha_url}/api/services/cover/{service}", headers=headers, json={"entity_id": entity},
            )
            data = json_response(resp, "Home Assistant")
            if not isinstance(data, list):
                raise ServiceError("Home Assistant 服务响应格式无效")
            return {"ok": True, "entity": entity, "action": action, "message": "操作请求已受理，请查询实体状态确认完成"}
    except httpx.RequestError as exc:
        raise connection_error("Home Assistant", command=action != "status") from exc
