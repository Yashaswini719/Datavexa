"""GET /health (Task 6.1).

Returns service + database connectivity. No credentials or sensitive config.
Degraded (DB unreachable) -> 503.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import get_db_ping

router = APIRouter()


@router.get("/health")
async def health(request: Request, db_ping=Depends(get_db_ping)):
    rid = getattr(request.state, "request_id", "-")
    try:
        ok = await db_ping()
    except Exception:
        ok = False
    if ok:
        return JSONResponse({"status": "ok", "components": {"database": "ok"}, "request_id": rid})
    return JSONResponse(
        {"status": "degraded", "components": {"database": "down"}, "request_id": rid},
        status_code=503,
    )
