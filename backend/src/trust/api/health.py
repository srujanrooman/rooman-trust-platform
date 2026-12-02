from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from trust import __version__
from trust.shared.db import check_database
from trust.shared.settings import get_settings

router = APIRouter(tags=["health"])


class Meta(BaseModel):
    service: str
    version: str
    environment: str


@router.get("/health/live")
def live() -> dict[str, str]:
    """Process is up. Never touches dependencies."""
    return {"status": "ok"}


@router.get("/health/ready")
def ready(request: Request) -> JSONResponse:
    """Dependencies required to serve traffic are reachable."""
    try:
        db_ok = check_database(request.app.state.ctx.engine)
    except Exception:  # noqa: BLE001 - readiness must report, not raise
        db_ok = False
    body = {"status": "ok" if db_ok else "unavailable", "checks": {"database": db_ok}}
    return JSONResponse(body, status_code=200 if db_ok else 503)


@router.get("/api/v1/meta", response_model=Meta)
def meta() -> Meta:
    return Meta(service="rooman-trust-api", version=__version__, environment=get_settings().env)
