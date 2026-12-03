"""FastAPI application factory with startup/shutdown lifecycle and security middleware."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine

from trust import __version__
from trust.api.health import router as health_router
from trust.modules.contracts.events import subscription as contracts_subscription
from trust.modules.contracts.router import router as contracts_router
from trust.modules.vendors.router import router as vendors_router
from trust.platform.administration.router import router as admin_router
from trust.platform.audit.router import router as audit_router
from trust.platform.context import PlatformContext, build_context
from trust.platform.identity.mailer import Mailer
from trust.platform.identity.oidc import JwksProvider
from trust.platform.identity.router import router as identity_router
from trust.platform.tenancy.router import router as tenancy_router
from trust.shared.errors import DomainError
from trust.shared.logging import configure_logging
from trust.shared.settings import Settings, get_settings
from trust.shared.storage import ObjectStorePort

log = logging.getLogger("trust.api")

_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


def create_app(
    settings: Settings | None = None,
    *,
    mailer: Mailer | None = None,
    jwks_provider: JwksProvider | None = None,
    engine: Engine | None = None,
    objects: ObjectStorePort | None = None,
) -> FastAPI:
    s = settings or get_settings()
    configure_logging()
    ctx: PlatformContext = build_context(
        s,
        engine=engine,
        mailer=mailer,
        jwks_provider=jwks_provider,
        objects=objects,
        event_subscriptions=[contracts_subscription()],
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        log.info("startup", extra={"ctx": {"env": s.env, "version": __version__}})
        yield
        ctx.engine.dispose()  # release pooled connections on shutdown
        log.info("shutdown")

    app = FastAPI(
        title="Rooman Trust API",
        version=__version__,
        docs_url="/docs" if s.docs_enabled else None,
        redoc_url="/redoc" if s.docs_enabled else None,
        openapi_url="/openapi.json" if s.docs_enabled else None,
        lifespan=lifespan,
    )
    app.state.ctx = ctx

    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Correlation-Id"],
        expose_headers=["X-Correlation-Id"],
        max_age=600,
    )

    @app.middleware("http")
    async def guard_and_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        correlation_id = request.headers.get("X-Correlation-Id") or uuid.uuid4().hex
        request.state.correlation_id = correlation_id
        length = request.headers.get("content-length")
        is_upload = request.method == "POST" and request.url.path.endswith("/documents")
        limit = s.max_upload_bytes + 65_536 if is_upload else s.max_request_bytes
        if length and length.isdigit() and int(length) > limit:
            response: Response = JSONResponse(
                {"type": "about:blank", "title": "Payload too large", "status": 413},
                status_code=413,
                media_type="application/problem+json",
            )
        else:
            response = await call_next(request)
        response.headers["X-Correlation-Id"] = correlation_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Cache-Control"] = "no-store"
        if request.url.path not in _DOC_PATHS:
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
        if s.env == "production":
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response

    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        body = {
            "type": f"https://rooman-trust.local/problems/{exc.code.lower()}",
            "title": exc.title,
            "status": exc.status,
            "code": exc.code,
            "detail": exc.detail,
            "correlation_id": getattr(request.state, "correlation_id", None),
            **exc.extra,
        }
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse(
            body, status_code=exc.status, media_type="application/problem+json", headers=headers
        )

    app.include_router(health_router)
    app.include_router(identity_router)
    app.include_router(tenancy_router)
    app.include_router(audit_router)
    app.include_router(admin_router)
    app.include_router(vendors_router)
    app.include_router(contracts_router)
    return app
