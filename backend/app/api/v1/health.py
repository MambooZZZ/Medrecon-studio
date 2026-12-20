"""Health check endpoint verifying PostgreSQL, Redis, and STORAGE_ROOT."""

from __future__ import annotations

import redis
from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_engine
from app.core.storage import get_storage

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> JSONResponse:
    checks: dict[str, str] = {}
    healthy = True

    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception:
        checks["postgres"] = "error"
        healthy = False

    try:
        client = redis.from_url(get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        client.close()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "error"
        healthy = False

    if get_storage().check_writable():
        checks["storage"] = "ok"
    else:
        checks["storage"] = "error"
        healthy = False

    return JSONResponse(
        status_code=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "ok" if healthy else "degraded", "checks": checks},
    )
