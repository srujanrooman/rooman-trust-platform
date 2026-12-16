"""SAML 2.0 Enterprise Identity HTTP API.

Endpoints:
- GET    /api/v1/auth/saml/metadata          SP metadata
- POST   /api/v1/auth/saml/auth              Initiate SP-initiated SSO
- POST   /api/v1/auth/saml/acs               Assertion Consumer Service (IdP posts here)
- POST   /api/v1/auth/saml/slo               Single Logout
- GET/POST/PATCH/DELETE /api/v1/auth/saml/idps  IdP configuration CRUD
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select as sa_select

from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.auth import get_ctx, get_principal
from trust.platform.identity.router import _set_cookie
from trust.platform.identity.saml_models import SamlIdentity, SamlIdpConfig
from trust.platform.identity.saml_service import (
    create_authn_request,
    create_idp_config,
    delete_idp_config,
    generate_sp_metadata,
    get_idp_config,
    list_idp_configs,
    process_acs_response,
    update_idp_config,
)
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed

router = APIRouter(prefix="/api/v1/auth/saml", tags=["saml"])


def _ctx(request: Request) -> PlatformContext:
    return get_ctx(request)


# --- Metadata ---


@router.get("/metadata")
def saml_metadata(
    request: Request,
    acs_url: str = Query(default="", min_length=1),
    slo_url: str | None = Query(default=None),
    p: Principal = Depends(get_principal),
) -> Response:
    """Return SAML SP metadata XML. Requires tenant.admin."""
    if not acs_url:
        # Default ACS URL is this service's ACS endpoint
        base = str(request.base_url).rstrip("/")
        acs_url = f"{base}/api/v1/auth/saml/acs"
    xml = generate_sp_metadata(_ctx(request), p, acs_url=acs_url, slo_url=slo_url)
    return Response(content=xml, media_type="application/xml")


# --- AuthN Request (SP-initiated SSO) ---


class AuthnRequestIn(BaseModel):
    idp_entity_id: str = Field(min_length=1, max_length=500)
    idp_sso_url: str = Field(min_length=1, max_length=1000)
    relay_state: str | None = Field(default=None, max_length=500)


@router.post("/auth")
def saml_auth(
    body: AuthnRequestIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Initiate SP-initiated SSO by redirecting to the IdP. Requires document.read."""
    return create_authn_request(
        _ctx(request),
        p,
        idp_entity_id=body.idp_entity_id,
        idp_sso_url=body.idp_sso_url,
        relay_state=body.relay_state,
    )


# --- ACS (IdP posts SAMLResponse here) ---


@router.post("/acs")
def saml_acs(
    request: Request,
    response: Response,
    SAMLResponse: str = Form(default=None),
    RelayState: str | None = Form(default=None),
) -> dict[str, Any]:
    """Assertion Consumer Service. Receives SAMLResponse from the IdP and issues
    a Rooman Trust session. No prior authentication required (public endpoint)."""
    if not SAMLResponse:
        raise ValidationFailed("SAMLResponse is required")
    issued = process_acs_response(
        _ctx(request),
        None,
        saml_response=SAMLResponse,
        relay_state=RelayState,
    )
    _set_cookie(request, response, issued)
    return {
        "access_token": issued.access_token,
        "token_type": "Bearer",
        "expires_in": issued.expires_in,
        "tenant_id": str(issued.tenant_id),
        "user_id": str(issued.user_id),
        "organizations": [
            {"tenant_id": str(m.tenant_id), "name": m.tenant_name, "slug": m.tenant_slug}
            for m in issued.memberships
        ],
    }


# --- SLO ---


@router.post("/slo")
def saml_slo(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Single Logout endpoint. Currently a placeholder; full SLO flow requires
    IdP-specific logout request handling."""
    return {"status": "slo_not_implemented"}


# --- IdP Config CRUD ---


class IdpConfigCreateIn(BaseModel):
    entity_id: str = Field(min_length=1, max_length=500)
    name: str = Field(min_length=1, max_length=200)
    sso_url: str = Field(min_length=1, max_length=1000)
    slo_url: str | None = Field(default=None, max_length=1000)
    x509_cert: str = Field(min_length=1)
    attribute_map: dict[str, str] = Field(default_factory=dict)
    is_active: bool = Field(default=True)
    auto_provision: bool = Field(default=False)


class IdpConfigUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    sso_url: str | None = Field(default=None, max_length=1000)
    slo_url: str | None = Field(default=None, max_length=1000)
    x509_cert: str | None = Field(default=None, min_length=1)
    attribute_map: dict[str, str] | None = None
    is_active: bool | None = None
    auto_provision: bool | None = None


class IdpConfigOut(BaseModel):
    id: str
    tenant_id: str
    entity_id: str
    name: str
    sso_url: str
    slo_url: str | None
    x509_cert: str
    attribute_map: dict[str, str]
    is_active: bool
    auto_provision: bool
    created_at: str
    updated_at: str


@router.post("/idps", status_code=201)
def create_idp(
    body: IdpConfigCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> IdpConfigOut:
    """Create a SAML IdP configuration. Requires tenant.admin."""
    result = create_idp_config(
        _ctx(request),
        p,
        entity_id=body.entity_id,
        name=body.name,
        sso_url=body.sso_url,
        slo_url=body.slo_url,
        x509_cert=body.x509_cert,
        attribute_map=body.attribute_map,
        is_active=body.is_active,
        auto_provision=body.auto_provision,
    )
    return IdpConfigOut(**result)


@router.get("/idps")
def list_idps(
    request: Request,
    p: Principal = Depends(get_principal),
) -> list[IdpConfigOut]:
    """List SAML IdP configurations. Requires tenant.admin."""
    items = list_idp_configs(_ctx(request), p)
    return [IdpConfigOut(**i) for i in items]


@router.get("/idps/{config_id}")
def get_idp(
    config_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> IdpConfigOut:
    """Get a single IdP configuration. Requires tenant.admin."""
    result = get_idp_config(_ctx(request), p, config_id)
    return IdpConfigOut(**result)


@router.patch("/idps/{config_id}")
def update_idp(
    config_id: uuid.UUID,
    body: IdpConfigUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> IdpConfigOut:
    """Update an IdP configuration. Requires tenant.admin."""
    result = update_idp_config(
        _ctx(request),
        p,
        config_id,
        name=body.name,
        sso_url=body.sso_url,
        slo_url=body.slo_url,
        x509_cert=body.x509_cert,
        attribute_map=body.attribute_map,
        is_active=body.is_active,
        auto_provision=body.auto_provision,
    )
    return IdpConfigOut(**result)


@router.delete("/idps/{config_id}")
def delete_idp(
    config_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Delete an IdP configuration. Requires tenant.admin."""
    return delete_idp_config(_ctx(request), p, config_id)


# --- Identity mappings ---


class SamlIdentityOut(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    idp_entity_id: str
    saml_subject: str
    name_id: str | None
    name_id_format: str | None
    email: str | None
    first_name: str | None
    last_name: str | None
    groups: list[str]
    last_login_at: str | None
    created_at: str
    updated_at: str


@router.get("/idps/{config_id}/identities")
def list_saml_identities(
    config_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> list[SamlIdentityOut]:
    """List SAML identity mappings for an IdP. Requires tenant.admin."""
    with tenant_session(p.tenant_id, _ctx(request).engine, p.user_id) as s:
        cfg = s.get(SamlIdpConfig, config_id)
        if cfg is None or cfg.tenant_id != p.tenant_id:
            raise NotFound("IdP configuration not found")
        rows = (
            s.execute(
                sa_select(SamlIdentity).where(
                    SamlIdentity.tenant_id == p.tenant_id,
                    SamlIdentity.idp_entity_id == cfg.entity_id,
                )
            )
            .scalars()
            .all()
        )
        return [SamlIdentityOut(**r.to_dict()) for r in rows]
