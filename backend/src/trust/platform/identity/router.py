"""Identity HTTP API: /api/v1/auth/* and /.well-known/jwks.json."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from trust.platform.authorization.models import MembershipRole, Role, RolePermission
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.identity import devices, mfa, service
from trust.platform.identity.auth import correlation_id_of, get_ctx, get_principal
from trust.platform.identity.models import AppUser
from trust.platform.tenancy import service as tenancy
from trust.platform.tenancy.models import Tenant
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, SessionInvalid
from trust.shared.settings import get_settings as _get_settings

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
    totp_code: str | None = Field(default=None, max_length=16)
    recovery_code: str | None = Field(default=None, max_length=32)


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


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)
    revoke_other_sessions: bool = True


class ProfileUpdateIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)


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
def register(
    body: RegisterIn,
    request: Request,
) -> dict[str, str]:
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
def login(
    body: LoginIn,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    issued = service.login(
        get_ctx(request),
        body.email,
        body.password,
        body.tenant_id,
        correlation_id_of(request),
        totp_code=body.totp_code,
        recovery_code=body.recovery_code,
    )
    return session_response(request, response, issued)


@router.post("/api/v1/auth/oidc/exchange")
def oidc_exchange(
    body: FederatedIn,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    issued = service.federated_login(
        get_ctx(request), body.id_token, body.tenant_id, correlation_id_of(request)
    )
    return session_response(request, response, issued)


@router.post("/api/v1/auth/refresh")
def refresh(
    request: Request,
    response: Response,
) -> dict[str, Any]:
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
def password_reset_request(
    body: ResetRequestIn,
    request: Request,
) -> dict[str, str]:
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


class VerifyEmailOtpIn(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=6, max_length=6)


class ResendOtpIn(BaseModel):
    email: EmailStr


@router.post("/api/v1/auth/verify-email-otp", status_code=204)
def verify_email_otp(body: VerifyEmailOtpIn, request: Request) -> Response:
    service.verify_email_otp(get_ctx(request), body.email, body.otp)
    return Response(status_code=204)


@router.post("/api/v1/auth/resend-verification-otp", status_code=202)
def resend_verification_otp(body: ResendOtpIn, request: Request) -> dict[str, str]:
    service.resend_verification_otp(get_ctx(request), body.email)
    return {"status": "accepted"}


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


@router.post("/api/v1/auth/change-password")
def change_password(
    body: ChangePasswordIn,
    request: Request,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.change_password(
        get_ctx(request),
        principal,
        current_password=body.current_password,
        new_password=body.new_password,
        revoke_other_sessions=body.revoke_other_sessions,
        correlation_id=correlation_id_of(request),
    )


@router.patch("/api/v1/auth/me")
def update_me(
    body: ProfileUpdateIn,
    request: Request,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.update_profile(
        get_ctx(request),
        principal,
        display_name=body.display_name,
        correlation_id=correlation_id_of(request),
    )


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


@router.get("/api/v1/settings")
def get_settings(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    authorize(p, "tenant.admin")
    if p.user_kind == "external":
        raise Forbidden("not available to vendor accounts")
    ctx = get_ctx(request)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id):
        settings = _get_settings()
        body: dict[str, Any] = {"tenant_id": str(p.tenant_id), "env": settings.env}
        # Infrastructure configuration (CORS origins, allowed hosts, upload limits, docs
        # exposure) is platform-operator data: tenant admins must not see it.
        if p.is_platform_admin:
            body.update(
                {
                    "cors_origin_list": settings.cors_origin_list,
                    "docs_enabled": settings.docs_enabled,
                    "docs_allowed_origins": getattr(settings, "docs_allowed_origins", []),
                    "max_upload_bytes": settings.max_upload_bytes,
                    "allowed_host_list": settings.allowed_host_list,
                }
            )
        return body


@router.get("/.well-known/jwks.json", tags=["identity"])
def jwks(request: Request) -> dict[str, Any]:
    return get_ctx(request).tokens.jwks()


# ------------------------------------------------------------------ Slice 1: MFA, WebAuthn, step-up & sessions


class TotpVerifyIn(BaseModel):
    code: str = Field(min_length=6, max_length=16)


class TotpDisableIn(BaseModel):
    code: str | None = Field(default=None, max_length=16)
    password: str | None = Field(default=None, max_length=256)


class WebauthnRegisterVerifyIn(BaseModel):
    credential_id: str = Field(min_length=1, max_length=512)
    client_data_json: str = Field(min_length=1)
    public_key_pem: str = Field(min_length=1)
    alg: str = Field(default="ES256", max_length=16)
    label: str = Field(default="Security Key", max_length=120)
    transports: list[str] | None = None


class WebauthnAssertionIn(BaseModel):
    credential_id: str = Field(min_length=1, max_length=512)
    client_data_json: str = Field(min_length=1)
    authenticator_data: str = Field(min_length=1)
    signature: str = Field(min_length=1)


class StepUpIn(BaseModel):
    password: str | None = Field(default=None, max_length=256)
    totp_code: str | None = Field(default=None, max_length=16)
    recovery_code: str | None = Field(default=None, max_length=32)
    webauthn_assertion: WebauthnAssertionIn | None = None


@router.get("/api/v1/auth/mfa/status")
def mfa_status(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return mfa.get_mfa_status(get_ctx(request), p)


@router.post("/api/v1/auth/mfa/totp/enroll")
def totp_enroll(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return mfa.enroll_totp(get_ctx(request), p)


@router.post("/api/v1/auth/mfa/totp/verify")
def totp_verify(
    body: TotpVerifyIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return mfa.verify_and_enable_totp(get_ctx(request), p, body.code)


@router.delete("/api/v1/auth/mfa/totp")
def totp_disable(
    body: TotpDisableIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return mfa.disable_totp(get_ctx(request), p, code=body.code, password=body.password)


@router.post("/api/v1/auth/webauthn/register/options")
def webauthn_reg_options(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    origin = request.headers.get("origin") or str(request.base_url).rstrip("/")
    rp_id = request.url.hostname or "localhost"
    return mfa.webauthn_register_options(get_ctx(request), p, rp_id=rp_id, origin=origin)


@router.post("/api/v1/auth/webauthn/register/verify", status_code=201)
def webauthn_reg_verify(
    body: WebauthnRegisterVerifyIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return mfa.webauthn_register_verify(
        get_ctx(request),
        p,
        credential_id=body.credential_id,
        client_data_json=body.client_data_json,
        public_key_pem=body.public_key_pem,
        alg=body.alg,
        label=body.label,
        transports=body.transports,
    )


@router.post("/api/v1/auth/webauthn/authenticate/options")
def webauthn_auth_opts(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    origin = request.headers.get("origin") or str(request.base_url).rstrip("/")
    rp_id = request.url.hostname or "localhost"
    return mfa.webauthn_auth_options(get_ctx(request), p, rp_id=rp_id, origin=origin)


@router.post("/api/v1/auth/webauthn/authenticate/verify")
def webauthn_auth_verify(
    body: WebauthnAssertionIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return mfa.webauthn_auth_verify(
        get_ctx(request),
        p,
        credential_id=body.credential_id,
        client_data_json=body.client_data_json,
        authenticator_data=body.authenticator_data,
        signature=body.signature,
    )


@router.delete("/api/v1/auth/webauthn/credentials/{cred_id}")
def webauthn_delete(
    cred_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return mfa.delete_webauthn_credential(get_ctx(request), p, cred_id)


@router.post("/api/v1/auth/step-up")
def step_up(
    body: StepUpIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return mfa.perform_step_up(
        get_ctx(request),
        p,
        password=body.password,
        totp_code=body.totp_code,
        recovery_code=body.recovery_code,
        webauthn_assertion=body.webauthn_assertion.model_dump()
        if body.webauthn_assertion
        else None,
    )


@router.get("/api/v1/auth/sessions")
def list_sessions(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return {"items": mfa.list_user_sessions(get_ctx(request), p)}


@router.delete("/api/v1/auth/sessions/{session_id}")
def revoke_session(
    session_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return mfa.revoke_user_session(get_ctx(request), p, session_id)


@router.post("/api/v1/auth/sessions/revoke-others")
def revoke_others(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return mfa.revoke_other_sessions(get_ctx(request), p)


class DeviceRegisterIn(BaseModel):
    device_name: str = Field(min_length=2, max_length=120)
    platform: str = Field(min_length=2, max_length=24)
    device_fingerprint: str = Field(min_length=8, max_length=128)
    app_version: str = Field(default="1.0.0", max_length=40)
    biometric_enabled: bool = False


@router.post("/api/v1/auth/devices/register", status_code=201)
def register_device(
    body: DeviceRegisterIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return devices.register_device(
        get_ctx(request),
        p,
        device_name=body.device_name,
        platform=body.platform,
        device_fingerprint=body.device_fingerprint,
        app_version=body.app_version,
        biometric_enabled=body.biometric_enabled,
    )


@router.get("/api/v1/auth/devices")
def list_devices(
    request: Request,
    all_tenant: bool = False,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return devices.list_devices(get_ctx(request), p, all_tenant=all_tenant)


@router.delete("/api/v1/auth/devices/{device_id}")
def revoke_device(
    device_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return devices.revoke_device(get_ctx(request), p, device_id)
