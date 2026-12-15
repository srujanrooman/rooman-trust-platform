"""FastAPI router for reusable platform integrations, API keys, webhooks, and scoped REST API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from trust.modules.forms.service import list_forms
from trust.modules.forms.submissions import create_submission, list_submissions
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.auth import get_principal
from trust.platform.integrations import service as int_svc
from trust.shared.rate_limit import enforce_api_key_rate_limit

router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])


def _ctx(request: Request) -> PlatformContext:
    return cast(PlatformContext, request.app.state.ctx)


class ApiKeyCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    scopes: list[str] = Field(min_length=1)
    expires_at: datetime | None = None


class WebhookCreateIn(BaseModel):
    product: str = "forms"
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=8, max_length=512)
    events: list[str] = Field(default_factory=lambda: ["form.submission.submitted"])
    field_mapping: dict[str, Any] = Field(default_factory=dict)


@router.post("/api-keys", status_code=201)
def create_key(
    body: ApiKeyCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return int_svc.create_api_key(
        _ctx(request), p, name=body.name, scopes=body.scopes, expires_at=body.expires_at
    )


@router.get("/api-keys")
def list_keys(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": int_svc.list_api_keys(_ctx(request), p)}


@router.delete("/api-keys/{key_id}")
def revoke_key(
    key_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return int_svc.revoke_api_key(_ctx(request), p, key_id)


@router.post("/webhooks", status_code=201)
def create_webhook(
    body: WebhookCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return int_svc.create_integration_webhook(
        _ctx(request),
        p,
        product=body.product,
        name=body.name,
        url=body.url,
        events=body.events,
        field_mapping=body.field_mapping,
    )


@router.get("/webhooks")
def list_webhooks(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": int_svc.list_integration_webhooks(_ctx(request), p)}


@router.get("/webhooks/{webhook_id}/deliveries")
def list_deliveries(
    webhook_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": int_svc.list_webhook_deliveries(_ctx(request), p, webhook_id)}


@router.post("/webhook-deliveries/{delivery_id}/retry")
def retry_delivery(
    delivery_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return int_svc.retry_webhook_delivery(_ctx(request), p, delivery_id)


def _api_key_principal(tenant_id: uuid.UUID, key_id: uuid.UUID, scopes: list[str]) -> Principal:
    perms: set[str] = set()
    if "forms.read" in scopes:
        perms.add("form.read")
    if "forms.write" in scopes:
        perms.update({"form.build", "form.read"})
    if "submissions.read" in scopes:
        perms.add("form.read")
    if "submissions.write" in scopes:
        perms.add("form.submit")
    return Principal(
        user_id=key_id,
        tenant_id=tenant_id,
        session_id=key_id,
        membership_id=key_id,
        kind="service",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset(perms),
        is_platform_admin=False,
        correlation_id=f"apikey-{key_id.hex[:12]}",
    )


@router.get("/forms")
def api_key_list_forms(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> dict[str, Any]:
    ctx = _ctx(request)
    tenant_id, key_row = int_svc.authenticate_api_key(ctx, x_api_key, "forms.read")
    enforce_api_key_rate_limit(ctx.settings, str(tenant_id), str(key_row.id))
    p = _api_key_principal(tenant_id, key_row.id, key_row.scopes)
    return {"items": list_forms(ctx, p)}


@router.get("/forms/{form_id}/submissions")
def api_key_list_submissions(
    form_id: uuid.UUID,
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> dict[str, Any]:
    ctx = _ctx(request)
    tenant_id, key_row = int_svc.authenticate_api_key(ctx, x_api_key, "submissions.read")
    enforce_api_key_rate_limit(ctx.settings, str(tenant_id), str(key_row.id))
    p = _api_key_principal(tenant_id, key_row.id, key_row.scopes)
    return {"items": list_submissions(ctx, p, form_id=form_id)}


class ApiSubmissionIn(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)
    client_submission_id: str | None = None


@router.post("/forms/{form_id}/submissions", status_code=201)
def api_key_create_submission(
    form_id: uuid.UUID,
    body: ApiSubmissionIn,
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> dict[str, Any]:
    ctx = _ctx(request)
    tenant_id, key_row = int_svc.authenticate_api_key(ctx, x_api_key, "submissions.write")
    enforce_api_key_rate_limit(ctx.settings, str(tenant_id), str(key_row.id))
    p = _api_key_principal(tenant_id, key_row.id, key_row.scopes)
    return create_submission(
        ctx,
        p,
        form_id,
        answers=body.answers,
        client_submission_id=body.client_submission_id,
    )


class WorkloadSyncIn(BaseModel):
    item_id: uuid.UUID
    namespace: str = Field(min_length=1, max_length=63)
    workload_name: str = Field(min_length=1, max_length=120)


@router.get("/vault/items")
def api_key_list_vault_items(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> dict[str, Any]:
    from sqlalchemy import select

    from trust.modules.vault.models import VaultItem
    from trust.shared.db import tenant_session

    ctx = _ctx(request)
    tenant_id, key_row = int_svc.authenticate_api_key(ctx, x_api_key, "vault.read_meta")
    enforce_api_key_rate_limit(ctx.settings, str(tenant_id), str(key_row.id))
    with tenant_session(tenant_id, ctx.engine, key_row.created_by) as s:
        rows = s.scalars(
            select(VaultItem).where(VaultItem.status == "active").order_by(VaultItem.name.asc())
        ).all()
        return {"items": [r.metadata_dict() for r in rows]}


@router.post("/vault/sync-secret")
def api_key_workload_sync_secret(
    body: WorkloadSyncIn,
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> dict[str, Any]:
    from trust.modules.vault.models import VaultItem
    from trust.platform.audit.service import record_tenant_event
    from trust.platform.security_audit.service import record_security_event
    from trust.shared.db import tenant_session
    from trust.shared.errors import Forbidden, NotFound
    from trust.shared.vault_crypto import build_vault_key_provider, decrypt_secret

    ctx = _ctx(request)
    tenant_id, key_row = int_svc.authenticate_api_key(ctx, x_api_key, "vault.workload_sync")
    enforce_api_key_rate_limit(ctx.settings, str(tenant_id), str(key_row.id))
    ns_tag = f"k8s-ns:{body.namespace.strip().lower()}"
    wl_tag = f"workload:{body.workload_name.strip().lower()}"

    with tenant_session(tenant_id, ctx.engine, key_row.created_by) as s:
        item = s.get(VaultItem, body.item_id)
        if item is None or item.status != "active":
            raise NotFound("active vault item not found")
        tags = {t.strip().lower() for t in (item.tags or [])}
        if ns_tag not in tags and wl_tag not in tags:
            raise Forbidden("item is not authorized for this namespace or workload")

        provider = build_vault_key_provider(ctx.settings)
        plaintext = decrypt_secret(
            provider,
            tenant_id=tenant_id,
            item_id=item.id,
            enc_version=item.enc_version,
            nonce=item.nonce,
            ciphertext=item.ciphertext,
            wrapped_dek=item.wrapped_dek,
            key_ref=item.key_ref,
        )
        try:
            secret_str = plaintext.decode("utf-8")
        finally:
            ba = bytearray(plaintext)
            for i in range(len(ba)):
                ba[i] = 0

        record_tenant_event(
            s,
            tenant_id=tenant_id,
            actor_id=key_row.created_by,
            actor_kind="service",
            action="vault.workload.secret_synced",
            resource_kind="vault_item",
            resource_id=item.id,
            outcome="ok",
            correlation_id=str(getattr(request.state, "correlation_id", "workload-sync")),
            metadata={"namespace": body.namespace, "workload": body.workload_name},
        )
        record_security_event(
            s,
            ctx,
            tenant_id=tenant_id,
            actor_id=key_row.created_by,
            actor_kind="service",
            category="vault",
            action="vault.workload.secret_synced",
            severity="info",
            resource_kind="vault_item",
            resource_id=str(item.id),
            outcome="ok",
            correlation_id=str(getattr(request.state, "correlation_id", "workload-sync")),
            metadata={"namespace": body.namespace, "workload": body.workload_name},
        )
        return {
            "item_id": str(item.id),
            "name": item.name,
            "key_ref": item.key_ref,
            "secret": secret_str,
        }
