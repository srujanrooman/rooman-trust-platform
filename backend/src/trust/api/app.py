"""FastAPI application factory with startup/shutdown lifecycle and security middleware."""

from __future__ import annotations

import contextlib
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine

from trust import __version__
from trust.api.ai_agents_router import router as ai_agents_router
from trust.api.ai_tools import build_tool_registry
from trust.api.ai_wiring import build_ai_gateway
from trust.api.health import router as health_router
from trust.api.integrations_router import router as integrations_router
from trust.api.workspace.router import router as workspace_router
from trust.modules.billing.router import router as billing_router
from trust.modules.calendar.router import router as calendar_router
from trust.modules.contracts.events import (
    sign_subscription as contracts_sign_subscription,
)
from trust.modules.contracts.events import (
    subscription as contracts_subscription,
)
from trust.modules.contracts.router import router as contracts_router
from trust.modules.documents.events import (
    invalidation_subscription as docs_invalidation_subscription,
)
from trust.modules.documents.router import router as documents_router
from trust.modules.forms.events import (
    lifecycle_subscription as forms_lifecycle_subscription,
)
from trust.modules.forms.events import (
    vendor_subscription as forms_vendor_subscription,
)
from trust.modules.forms.router import router as forms_router
from trust.modules.notifications.events import privacy_deadline_subscription
from trust.modules.notifications.router import router as notifications_router
from trust.modules.privacy_compliance.compliance_reports_router import (
    router as compliance_reports_router,
)
from trust.modules.privacy_compliance.depth_router import router as privacy_depth_router
from trust.modules.privacy_compliance.frameworks_router import router as grc_frameworks_router
from trust.modules.privacy_compliance.router import router as privacy_router
from trust.modules.trust_ai.plan_router import router as trust_ai_plan_router
from trust.modules.trust_ai.router import router as trust_ai_router
from trust.modules.trust_ai.training_router import router as ai_training_router
from trust.modules.vault.router import router as vault_router
from trust.modules.vendors.router import router as vendors_router
from trust.modules.workflow.router import router as workflow_router
from trust.platform.administration.router import router as admin_router
from trust.platform.audit.router import router as audit_router
from trust.platform.context import PlatformContext, build_context
from trust.platform.enterprise_identity.router import (
    admin_router as enterprise_identity_admin_router,
)
from trust.platform.enterprise_identity.router import scim_router
from trust.platform.identity.mailer import Mailer
from trust.platform.identity.oidc import JwksProvider
from trust.platform.identity.router import router as identity_router
from trust.platform.identity.saml_router import router as saml_router
from trust.platform.links.router import router as links_router
from trust.platform.security_audit.router import router as security_audit_router
from trust.platform.security_audit.ueba_router import router as ueba_router
from trust.platform.sign.router import router as sign_router
from trust.platform.tenancy.region_router import router as region_router
from trust.platform.tenancy.router import router as tenancy_router
from trust.shared.errors import DomainError, RateLimited
from trust.shared.logging import configure_logging
from trust.shared.rate_limiter import build_redis_limiter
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
        event_subscriptions=[
            contracts_subscription(),
            contracts_sign_subscription(),
            forms_vendor_subscription(),
            forms_lifecycle_subscription(),
            docs_invalidation_subscription(),
            privacy_deadline_subscription(),
        ],
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        log.info("startup", extra={"ctx": {"env": s.env, "version": __version__}})
        yield
        collab_hub = getattr(app.state, "collab_hub", None)
        if collab_hub is not None:
            with contextlib.suppress(Exception):
                await collab_hub.close()
        limiter = getattr(app.state, "rate_limiter", None)
        if limiter is not None and hasattr(limiter.redis, "close"):
            with contextlib.suppress(Exception):
                limiter.redis.close()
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
    app.state.ai_gateway = build_ai_gateway(ctx.engine)
    app.state.ai_tool_registry = build_tool_registry()
    app.state.rate_limiter = build_redis_limiter(s.redis_url)
    app.state.metrics = {"requests_total": 0, "requests_4xx": 0, "requests_5xx": 0}

    if s.allowed_host_list and s.allowed_host_list != ["*"]:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=s.allowed_host_list)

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
        is_upload = request.method == "POST" and (
            request.url.path.endswith("/documents")
            or (
                request.url.path.startswith("/api/v1/documents/")
                and request.url.path.endswith("/versions")
            )
            or (
                request.url.path.startswith("/api/v1/form-submissions/")
                and request.url.path.endswith("/attachments")
            )
            or (
                request.url.path.startswith("/api/v1/privacy/")
                and request.url.path.endswith("/evidence")
            )
        )
        limit = s.max_upload_bytes + 65_536 if is_upload else s.max_request_bytes
        limiter = getattr(app.state, "rate_limiter", None)
        is_abuse_path = request.url.path.startswith(
            (
                "/api/v1/auth/login",
                "/api/v1/auth/register",
                "/api/v1/auth/oidc/exchange",
                "/api/v1/auth/password-reset",
                "/api/v1/auth/refresh",
                "/api/v1/f/",
            )
        )
        is_api_key_path = request.url.path.startswith("/api/v1/integrations")
        if length and length.isdigit() and int(length) > limit:
            response: Response = JSONResponse(
                {"type": "about:blank", "title": "Payload too large", "status": 413},
                status_code=413,
                media_type="application/problem+json",
            )
        elif limiter is not None and (is_abuse_path or is_api_key_path):
            client_ip = request.client.host if request.client else "unknown"
            # Pre-authentication flood control. The per-key quota in the router only applies
            # after a key authenticates, so invalid-key traffic needs its own per-IP bucket.
            # In production a Redis outage rejects (fail closed) rather than lifting the limit.
            allowed, retry_after = limiter.check_sync(
                "apikey-ip" if is_api_key_path else "auth",
                f"{client_ip}" if is_api_key_path else f"{client_ip}:{request.url.path}",
                limit=600 if is_api_key_path else 30,
                ttl=60,
                fail_closed=s.env == "production",
            )
            if not allowed:
                response = JSONResponse(
                    {
                        "type": "https://rooman-trust.local/problems/rate_limited",
                        "title": "Rate limit exceeded",
                        "status": 429,
                        "code": "RATE_LIMITED",
                        "detail": "Rate limit exceeded",
                        "correlation_id": correlation_id,
                    },
                    status_code=429,
                    media_type="application/problem+json",
                    headers={"Retry-After": str(retry_after or 60)},
                )
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        m = app.state.metrics
        m["requests_total"] += 1
        if 400 <= response.status_code < 500:
            m["requests_4xx"] += 1
        elif response.status_code >= 500:
            m["requests_5xx"] += 1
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
        headers: dict[str, str] = {}
        if exc.status == 401:
            headers["WWW-Authenticate"] = "Bearer"
        elif exc.status == 429:
            retry_after = (
                int(exc.retry_after)
                if isinstance(exc, RateLimited) and exc.retry_after is not None
                else exc.extra.get("retry_after") or 60
            )
            headers["Retry-After"] = str(retry_after)
        return JSONResponse(
            body, status_code=exc.status, media_type="application/problem+json", headers=headers
        )

    app.include_router(health_router)
    app.include_router(identity_router)
    app.include_router(saml_router)
    app.include_router(tenancy_router)
    app.include_router(region_router)
    app.include_router(audit_router)
    app.include_router(admin_router)
    app.include_router(vendors_router)
    app.include_router(contracts_router)
    app.include_router(forms_router)
    app.include_router(billing_router)
    app.include_router(documents_router)
    app.include_router(calendar_router)
    app.include_router(workflow_router)
    app.include_router(notifications_router)
    app.include_router(vault_router)
    app.include_router(trust_ai_router)
    app.include_router(trust_ai_plan_router)
    app.include_router(links_router)
    app.include_router(ai_agents_router)
    app.include_router(ai_training_router)
    app.include_router(privacy_router)
    app.include_router(grc_frameworks_router)
    app.include_router(privacy_depth_router)
    app.include_router(compliance_reports_router)
    app.include_router(sign_router)
    app.include_router(integrations_router)
    app.include_router(scim_router)
    app.include_router(enterprise_identity_admin_router)
    app.include_router(security_audit_router)
    app.include_router(ueba_router)
    app.include_router(workspace_router)
    return app
