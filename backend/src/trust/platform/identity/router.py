"""Identity HTTP API: /api/v1/auth/* and /.well-known/jwks.json."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from trust.platform.authorization.models import MembershipRole, Role, RolePermission
from trust.platform.authorization.policy import Principal
from trust.platform.identity import service
from trust.platform.identity.auth import correlation_id_of, get_ctx, get_principal
from trust.platform.identity.models import AppUser
from trust.platform.tenancy import service as tenancy
from trust.platform.tenancy.models import Tenant
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, SessionInvalid

router = APIRouter(tags=["identity"])
COOKIE = "trust_refresh"
COOKIE_PATH = "/api/v1/auth"


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    display_name: str = Field(min_length=1, max_length=200)
    organization_name: str = Field(min_length=2, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    tenant_id: uuid.UUID | None = None


class FederatedIn(BaseModel):
    id_token: str = Field(min_length=10, max_length=8192)
    tenant_id: uuid.UUID | None = None


class SwitchIn(BaseModel):
    tenant_id: uuid.UUID


class ResetRequestIn(BaseModel):
    email: EmailStr


class ResetConfirmIn(BaseModel):
    token: str = Field(min_length=10, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=256)


class AcceptIn(BaseModel):
    token: str = Field(min_length=10, max_length=300)
    display_name: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, max_length=256)
    id_token: str | None = Field(default=None, max_length=8192)


def _session_body(issued: service.IssuedSession) -> dict[str, Any]:
    return {
        "access_token": issued.access_token,
        "token_type": "Bearer",
        "expires_in": issued.expires_in,
        "tenant_id": str(issued.tenant_id),
        "organizations": [
            {"tenant_id": str(m.tenant_id), "name": m.tenant_name, "slug": m.tenant_slug}
            for m in issued.memberships
        ],
    }


def _set_cookie(request: Request, response: Response, issued: service.IssuedSession) -> None:
    s = get_ctx(request).settings
    response.set_cookie(
        COOKIE,
        issued.refresh_cookie,
        max_age=s.refresh_absolute_ttl_seconds,
        httponly=True,
        secure=s.cookie_secure,
        samesite="strict",
        path=COOKIE_PATH,
    )


def _check_origin(request: Request) -> None:
    """CSRF defence in depth for the cookie-authenticated endpoints (SameSite=Strict is the
    primary control): a present Origin must be one of ours."""
    origin = request.headers.get("Origin")
    if origin is not None and origin not in get_ctx(request).settings.cors_origin_list:
        raise Forbidden("origin not allowed", code="ORIGIN_NOT_ALLOWED")


def session_response(
    request: Request, response: Response, issued: service.IssuedSession
) -> dict[str, Any]:
    _set_cookie(request, response, issued)
    return _session_body(issued)


@router.post("/api/v1/auth/register", status_code=202)
def register(body: RegisterIn, request: Request) -> dict[str, str]:
    tenancy.register_organization(
        get_ctx(request),
        body.email,
        body.password,
        body.display_name,
        body.organization_name,
        correlation_id_of(request),
    )
    # Identical response whether or not the address was already registered.
    return {"status": "accepted"}


@router.post("/api/v1/auth/login")
def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    issued = service.login(
        get_ctx(request), body.email, body.password, body.tenant_id, correlation_id_of(request)
    )
    return session_response(request, response, issued)


@router.post("/api/v1/auth/oidc/exchange")
def oidc_exchange(body: FederatedIn, request: Request, response: Response) -> dict[str, Any]:
    issued = service.federated_login(
        get_ctx(request), body.id_token, body.tenant_id, correlation_id_of(request)
    )
    return session_response(request, response, issued)


@router.post("/api/v1/auth/refresh")
def refresh(request: Request, response: Response) -> dict[str, Any]:
    _check_origin(request)
    cookie = request.cookies.get(COOKIE)
    if not cookie:
        raise SessionInvalid("no refresh credential")
    issued = service.refresh(get_ctx(request), cookie, correlation_id_of(request))
    return session_response(request, response, issued)


@router.post("/api/v1/auth/logout", status_code=204)
def logout(request: Request, response: Response) -> Response:
    _check_origin(request)
    service.logout(get_ctx(request), request.cookies.get(COOKIE), None)
    out = Response(status_code=204)
    out.delete_cookie(COOKIE, path=COOKIE_PATH)
    return out


@router.post("/api/v1/auth/switch-tenant")
def switch_tenant(
    body: SwitchIn,
    request: Request,
    response: Response,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    issued = service.switch_tenant(
        get_ctx(request),
        principal.user_id,
        principal.session_id,
        body.tenant_id,
        principal.correlation_id,
    )
    return session_response(request, response, issued)


@router.post("/api/v1/auth/password-reset/request", status_code=202)
def password_reset_request(body: ResetRequestIn, request: Request) -> dict[str, str]:
    service.request_password_reset(get_ctx(request), body.email, correlation_id_of(request))
    return {"status": "accepted"}


@router.post("/api/v1/auth/password-reset/confirm", status_code=204)
def password_reset_confirm(body: ResetConfirmIn, request: Request) -> Response:
    service.confirm_password_reset(
        get_ctx(request), body.token, body.new_password, correlation_id_of(request)
    )
    return Response(status_code=204)


@router.post("/api/v1/auth/verify-email", status_code=204)
def verify_email(body: TokenIn, request: Request) -> Response:
    service.verify_email(get_ctx(request), body.token)
    return Response(status_code=204)


@router.post("/api/v1/invitations/accept")
def accept_invitation(body: AcceptIn, request: Request, response: Response) -> dict[str, Any]:
    issued = tenancy.accept_invitation(
        get_ctx(request),
        body.token,
        display_name=body.display_name,
        password=body.password,
        id_token=body.id_token,
        correlation_id=correlation_id_of(request),
    )
    return session_response(request, response, issued)


@router.get("/api/v1/auth/me")
def me(request: Request, principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    ctx = get_ctx(request)
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as s:
        user = s.get(AppUser, principal.user_id)
        tenant = s.get(Tenant, principal.tenant_id)
        roles = (
            s.execute(
                select(Role.key)
                .join(MembershipRole, MembershipRole.role_id == Role.id)
                .where(MembershipRole.membership_id == principal.membership_id)
            )
            .scalars()
            .all()
        )
        assert user is not None and tenant is not None
        _ = RolePermission  # permissions already resolved on the principal
        return {
            "user": {
                "id": str(user.id),
                "email": user.email,
                "display_name": user.display_name,
                "email_verified": user.email_verified,
            },
            "tenant": {"id": str(tenant.id), "name": tenant.name, "slug": tenant.slug},
            "roles": sorted(roles),
            "permissions": sorted(principal.permissions),
            "is_platform_admin": principal.is_platform_admin,
        }


@router.get("/.well-known/jwks.json", tags=["identity"])
def jwks(request: Request) -> dict[str, Any]:
    return get_ctx(request).tokens.jwks()
