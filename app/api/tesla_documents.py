"""Authenticated downloads for documents returned by the Tesla API."""
import json

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from app.services.errors import ServiceError
from app.services.tesla_fleet import fetch_document

router = APIRouter(tags=["tesla-documents"])


@router.get("/tesla/documents/download")
async def download_document(
    endpoint_id: str = Query(..., max_length=80),
    arguments: str = Query("{}", max_length=4096),
):
    try:
        values = json.loads(arguments)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="文档参数必须为有效 JSON")
    if not isinstance(values, dict):
        raise HTTPException(status_code=400, detail="文档参数必须为对象")
    try:
        content, _ = await fetch_document(endpoint_id, values)
    except ServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="tesla-invoice.pdf"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
