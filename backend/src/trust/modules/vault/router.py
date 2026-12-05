"""Step 17.3: Vault HTTP API (/api/v1/vault* and platform recovery grant endpoint)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field, SecretStr

from trust.modules.vault import grants, service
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


class VaultItemUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    tags: list[str] | None = Field(default=None, max_length=20)
    rotation_due_on: date | None = None


class VaultItemRotateIn(BaseModel):
    secret_value: SecretStr
    rotation_due_on: date | None = None


class VaultItemArchiveIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class VaultRevealIn(BaseModel):
    justification: str = Field(min_length=5, max_length=500)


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
    out = service.reveal_item_secret(get_ctx(request), p, item_id, justification=body.justification)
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
