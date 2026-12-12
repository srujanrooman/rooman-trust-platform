"""Step 17.3: Vault HTTP API (/api/v1/vault* and platform recovery grant endpoint)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field, SecretStr

from trust.modules.vault import credentials, grants, service
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal, require_platform_admin

router = APIRouter(prefix="/api/v1", tags=["vault"])


class VaultItemCreateIn(BaseModel):
    kind: str = Field(min_length=2, max_length=30)
    name: str = Field(min_length=1, max_length=200)
    secret_value: SecretStr
    description: str | None = Field(default=None, max_length=1000)
    tags: list[str] | None = Field(default=None, max_length=20)
    rotation_due_on: date | None = None
    policy_id: uuid.UUID | None = None


class VaultItemUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    tags: list[str] | None = Field(default=None, max_length=20)
    rotation_due_on: date | None = None
    policy_id: uuid.UUID | None = None


class VaultItemRotateIn(BaseModel):
    secret_value: SecretStr
    rotation_due_on: date | None = None


class VaultItemArchiveIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class VaultRevealIn(BaseModel):
    justification: str = Field(min_length=5, max_length=500)
    totp_code: str | None = Field(default=None, max_length=16)
    password: str | None = Field(default=None, max_length=256)


class VaultAccessRequestIn(BaseModel):
    justification: str = Field(min_length=5, max_length=500)
    ttl_hours: int = Field(default=24, ge=1, le=168)


class VaultDirectGrantIn(BaseModel):
    principal_id: uuid.UUID
    justification: str = Field(min_length=5, max_length=500)
    ttl_hours: int = Field(default=24, ge=1, le=168)


class VaultGrantDecisionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class VaultGrantDenyIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class VaultRecoveryGrantIn(BaseModel):
    item_id: uuid.UUID
    membership_id: uuid.UUID
    justification: str = Field(min_length=10, max_length=500)
    ttl_hours: int = Field(default=4, ge=1, le=4)


# ------------------------------------------------------------------ items


@router.post("/vault/items", status_code=201)
def create_item(
    body: VaultItemCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.create_item(
        get_ctx(request),
        p,
        kind=body.kind,
        name=body.name,
        secret_value=body.secret_value.get_secret_value(),
        description=body.description,
        tags=body.tags,
        rotation_due_on=body.rotation_due_on,
        policy_id=body.policy_id,
    )


@router.get("/vault/items")
def list_items(
    request: Request,
    kind: str | None = Query(default=None, max_length=30),
    status: str | None = Query(default=None, max_length=20),
    rotation_due_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": service.list_items(
            get_ctx(request),
            p,
            kind=kind,
            status=status,
            rotation_due_only=rotation_due_only,
            limit=limit,
            offset=offset,
        )
    }


@router.get("/vault/items/{item_id}")
def get_item(
    item_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.get_item(get_ctx(request), p, item_id)


@router.patch("/vault/items/{item_id}")
def update_item_metadata(
    item_id: uuid.UUID,
    body: VaultItemUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    fields = body.model_fields_set
    kwargs: dict[str, Any] = {}
    if "name" in fields:
        kwargs["name"] = body.name
    if "description" in fields:
        kwargs["description"] = body.description
    if "tags" in fields:
        kwargs["tags"] = body.tags
    if "rotation_due_on" in fields:
        kwargs["rotation_due_on"] = body.rotation_due_on
    return service.update_item_metadata(get_ctx(request), p, item_id, **kwargs)


@router.post("/vault/items/{item_id}/rotate")
def rotate_item(
    item_id: uuid.UUID,
    body: VaultItemRotateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if "rotation_due_on" in body.model_fields_set:
        kwargs["rotation_due_on"] = body.rotation_due_on
    return service.rotate_item_secret(
        get_ctx(request),
        p,
        item_id,
        secret_value=body.secret_value.get_secret_value(),
        **kwargs,
    )


@router.post("/vault/items/{item_id}/archive")
def archive_item(
    item_id: uuid.UUID,
    request: Request,
    body: VaultItemArchiveIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.archive_item(get_ctx(request), p, item_id, reason=body.reason if body else None)


@router.post("/vault/items/{item_id}/reveal")
def reveal_item(
    item_id: uuid.UUID,
    body: VaultRevealIn,
    request: Request,
    response: Response,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    out = service.reveal_item_secret(
        get_ctx(request),
        p,
        item_id,
        justification=body.justification,
        totp_code=body.totp_code,
        password=body.password,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return out


@router.get("/vault/items/{item_id}/access-log")
def list_access_log(
    item_id: uuid.UUID,
    request: Request,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": service.list_access_log(get_ctx(request), p, item_id, limit=limit, offset=offset)
    }


# ------------------------------------------------------------------ grants


@router.post("/vault/items/{item_id}/access-requests", status_code=201)
def request_access(
    item_id: uuid.UUID,
    body: VaultAccessRequestIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return grants.request_access(
        get_ctx(request),
        p,
        item_id,
        justification=body.justification,
        ttl_hours=body.ttl_hours,
    )


@router.post("/vault/items/{item_id}/grants", status_code=201)
def create_direct_grant(
    item_id: uuid.UUID,
    body: VaultDirectGrantIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return grants.create_direct_grant(
        get_ctx(request),
        p,
        item_id,
        principal_id=body.principal_id,
        justification=body.justification,
        ttl_hours=body.ttl_hours,
    )


@router.get("/vault/items/{item_id}/grants")
def list_grants(
    item_id: uuid.UUID,
    request: Request,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": grants.list_grants(get_ctx(request), p, item_id, limit=limit, offset=offset)}


@router.post("/vault/grants/{grant_id}/approve")
def approve_grant(
    grant_id: uuid.UUID,
    request: Request,
    body: VaultGrantDecisionIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return grants.approve_grant(get_ctx(request), p, grant_id, reason=body.reason if body else None)


@router.post("/vault/grants/{grant_id}/deny")
def deny_grant(
    grant_id: uuid.UUID,
    body: VaultGrantDenyIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return grants.deny_grant(get_ctx(request), p, grant_id, reason=body.reason)


@router.post("/vault/grants/{grant_id}/revoke")
def revoke_grant(
    grant_id: uuid.UUID,
    request: Request,
    body: VaultGrantDecisionIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return grants.revoke_grant(get_ctx(request), p, grant_id, reason=body.reason if body else None)


@router.post("/vault/grants/{grant_id}/expire")
def expire_grant(
    grant_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return grants.expire_grant(get_ctx(request), p, grant_id)


@router.post("/platform/tenants/{tenant_id}/vault-recovery-grant", status_code=201)
def issue_recovery_grant(
    tenant_id: uuid.UUID,
    body: VaultRecoveryGrantIn,
    request: Request,
    p: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    return grants.issue_recovery_grant(
        get_ctx(request),
        p,
        tenant_id=tenant_id,
        item_id=body.item_id,
        membership_id=body.membership_id,
        justification=body.justification,
        ttl_hours=body.ttl_hours,
    )


# ------------------------------------------------------------------ Slice 2: generator, policies, health, history, auto-rotate


class GeneratePasswordIn(BaseModel):
    length: int = Field(default=20, ge=8, le=128)
    include_upper: bool = True
    include_lower: bool = True
    include_digits: bool = True
    include_symbols: bool = True
    exclude_ambiguous: bool = True


class AssessPasswordIn(BaseModel):
    secret_value: SecretStr
    allow_external_hibp: bool = False


class PasswordPolicyCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    is_default: bool = False
    min_length: int = Field(default=12, ge=6, le=128)
    max_length: int = Field(default=128, ge=6, le=128)
    require_upper: bool = True
    require_lower: bool = True
    require_digit: bool = True
    require_symbol: bool = True
    max_age_days: int | None = Field(default=90, ge=1, le=3650)
    forbid_reuse: bool = True
    check_breach: bool = True


class AutoRotateIn(BaseModel):
    adapter: str = Field(default="rooman_api_key", max_length=40)
    target_ref: str | None = Field(default=None, max_length=255)


@router.post("/vault/generate-password")
def generate_password_endpoint(
    body: GeneratePasswordIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    _ = p
    return credentials.generate_password(
        length=body.length,
        include_upper=body.include_upper,
        include_lower=body.include_lower,
        include_digits=body.include_digits,
        include_symbols=body.include_symbols,
        exclude_ambiguous=body.exclude_ambiguous,
    )


@router.post("/vault/assess-password")
def assess_password_endpoint(
    body: AssessPasswordIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    _ = p
    raw = body.secret_value.get_secret_value()
    strength = credentials.assess_password_strength(raw)
    breach = credentials.check_password_breached(
        raw, allow_external_hibp=body.allow_external_hibp
    )
    return {**strength, **breach}


@router.post("/vault/policies", status_code=201)
def create_policy(
    body: PasswordPolicyCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return credentials.create_password_policy(
        get_ctx(request),
        p,
        name=body.name,
        is_default=body.is_default,
        min_length=body.min_length,
        max_length=body.max_length,
        require_upper=body.require_upper,
        require_lower=body.require_lower,
        require_digit=body.require_digit,
        require_symbol=body.require_symbol,
        max_age_days=body.max_age_days,
        forbid_reuse=body.forbid_reuse,
        check_breach=body.check_breach,
    )


@router.get("/vault/policies")
def list_policies(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": credentials.list_password_policies(get_ctx(request), p)}


@router.delete("/vault/policies/{policy_id}")
def delete_policy(
    policy_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return credentials.delete_password_policy(get_ctx(request), p, policy_id)


@router.get("/vault/health")
def vault_health(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return credentials.get_vault_health(get_ctx(request), p)


@router.post("/vault/reminders")
def vault_reminders(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return credentials.send_renewal_reminders(get_ctx(request), p)


@router.get("/vault/items/{item_id}/versions")
def list_versions(
    item_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": credentials.list_item_versions(get_ctx(request), p, item_id)}


@router.post("/vault/items/{item_id}/versions/{version_no}/restore")
def restore_version(
    item_id: uuid.UUID,
    version_no: int,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return credentials.restore_item_version(
        get_ctx(request), p, item_id, version_no=version_no
    )


@router.post("/vault/items/{item_id}/auto-rotate")
def auto_rotate(
    item_id: uuid.UUID,
    body: AutoRotateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return credentials.rotate_with_adapter(
        get_ctx(request),
        p,
        item_id,
        adapter=body.adapter,
        target_ref=body.target_ref,
    )


class AutofillAuditIn(BaseModel):
    origin: str = Field(min_length=4, max_length=255)
    action_type: str = Field(default="autofill", max_length=32)


@router.post("/vault/items/{item_id}/autofill-audit")
def record_autofill_audit(
    item_id: uuid.UUID,
    body: AutofillAuditIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    from trust.modules.vault._common import check_perm
    from trust.modules.vault.models import VaultItem
    from trust.platform.security_audit.service import record_security_event
    from trust.shared.db import tenant_session
    from trust.shared.errors import NotFound, ValidationFailed

    check_perm(get_ctx(request), p, "vault.item.read_meta")
    if body.action_type not in ("autofill", "clipboard_copy"):
        raise ValidationFailed("action_type must be 'autofill' or 'clipboard_copy'")
    ctx = get_ctx(request)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        item = s.get(VaultItem, item_id)
        if item is None:
            raise NotFound("vault item not found")
        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="vault",
            action=f"vault.extension.{body.action_type}",
            severity="info",
            resource_kind="vault_item",
            resource_id=str(item.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"origin": body.origin[:255], "item_name": item.name},
        )
    return {"recorded": True}
