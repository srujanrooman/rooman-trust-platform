from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse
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


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> PlainTextResponse:
    """Prometheus text exposition for internal scraper (not exposed publicly by nginx.prod.conf)."""
    m: dict[str, int] = getattr(request.app.state, "metrics", {})
    lines = [
        "# HELP trust_up Whether the Rooman Trust API process is running.",
        "# TYPE trust_up gauge",
        "trust_up 1",
        "# HELP trust_http_requests_total Total HTTP requests handled.",
        "# TYPE trust_http_requests_total counter",
        f"trust_http_requests_total {m.get('requests_total', 0)}",
        "# HELP trust_http_requests_4xx_total Total HTTP 4xx responses.",
        "# TYPE trust_http_requests_4xx_total counter",
        f"trust_http_requests_4xx_total {m.get('requests_4xx', 0)}",
        "# HELP trust_http_requests_5xx_total Total HTTP 5xx responses.",
        "# TYPE trust_http_requests_5xx_total counter",
        f"trust_http_requests_5xx_total {m.get('requests_5xx', 0)}",
    ]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
