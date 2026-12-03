"""Contract template and clause library use-cases."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select

from trust.modules.contracts._common import (
    InvalidTransition,
    audit_event,
    check_perm,
    is_external,
    now_utc,
)
from trust.modules.contracts.catalogue import CONTRACT_TYPES
from trust.modules.contracts.models import ClauseLibraryItem, ContractTemplate
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed


def _template_view(t: ContractTemplate) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "name": t.name,
        "contract_type": t.contract_type,
        "description": t.description,
        "body_template": t.body_template,
        "status": t.status,
        "version_no": t.version_no,
        "approved_at": t.approved_at.isoformat() if t.approved_at else None,
        "created_at": t.created_at.isoformat(),
    }


def _clause_view(c: ClauseLibraryItem) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "key": c.key,
        "title": c.title,
        "category": c.category,
        "body": c.body,
        "status": c.status,
        "version_no": c.version_no,
        "created_at": c.created_at.isoformat(),
    }


def list_templates(
    ctx: PlatformContext, p: Principal, status: str | None = None
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        q = select(ContractTemplate).order_by(ContractTemplate.created_at.desc())
        if status:
            q = q.where(ContractTemplate.status == status)
        return [_template_view(t) for t in s.execute(q).scalars()]


def create_template(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    contract_type: str,
    description: str | None,
    body_template: str,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if contract_type not in CONTRACT_TYPES:
        raise ValidationFailed(f"contract_type must be one of: {', '.join(sorted(CONTRACT_TYPES))}")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        t = ContractTemplate(
            tenant_id=p.tenant_id,
            name=name.strip(),
            contract_type=contract_type,
            description=description.strip() if description else None,
            body_template=body_template,
            created_by=p.user_id,
        )
        s.add(t)
        s.flush()
        audit_event(s, p, "contract_template.created", "contract_template", t.id)
        return _template_view(t)


def transition_template(
    ctx: PlatformContext, p: Principal, template_id: uuid.UUID, action: str
) -> dict[str, Any]:
    if action == "approve":
        check_perm(ctx, p, "contract.approve")
    elif action == "retire":
        check_perm(ctx, p, "contract.edit")
    else:
        raise NotFound("unknown template action")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        t = s.get(ContractTemplate, template_id)
        if t is None:
            raise NotFound("template not found")
        if action == "approve":
            if t.status != "draft":
                raise InvalidTransition("only draft templates can be approved")
            t.status = "approved"
            t.approved_by = p.user_id
            t.approved_at = now_utc()
        else:
            if t.status == "retired":
                raise InvalidTransition("template is already retired")
            t.status = "retired"
        t.updated_at = now_utc()
        audit_event(s, p, f"contract_template.{t.status}", "contract_template", t.id)
        return _template_view(t)


def list_clauses(
    ctx: PlatformContext, p: Principal, status: str | None = None
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        q = select(ClauseLibraryItem).order_by(
            ClauseLibraryItem.key, ClauseLibraryItem.version_no.desc()
        )
        if status:
            q = q.where(ClauseLibraryItem.status == status)
        return [_clause_view(c) for c in s.execute(q).scalars()]


def create_clause(
    ctx: PlatformContext,
    p: Principal,
    *,
    key: str,
    title: str,
    category: str,
    body: str,
    version_no: int = 1,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    clean_key = key.strip().lower().replace(" ", "_")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        existing = s.execute(
            select(ClauseLibraryItem).where(
                ClauseLibraryItem.key == clean_key,
                ClauseLibraryItem.version_no == version_no,
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise Conflict("clause key and version already exist")
        c = ClauseLibraryItem(
            tenant_id=p.tenant_id,
            key=clean_key,
            title=title.strip(),
            category=category.strip().lower(),
            body=body,
            version_no=version_no,
            owner_id=p.user_id,
            created_by=p.user_id,
        )
        s.add(c)
        s.flush()
        audit_event(s, p, "clause_library.created", "clause_library_item", c.id)
        return _clause_view(c)


def transition_clause(
    ctx: PlatformContext, p: Principal, clause_id: uuid.UUID, action: str
) -> dict[str, Any]:
    if action == "approve":
        check_perm(ctx, p, "contract.approve")
    elif action == "retire":
        check_perm(ctx, p, "contract.edit")
    else:
        raise NotFound("unknown clause action")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = s.get(ClauseLibraryItem, clause_id)
        if c is None:
            raise NotFound("clause not found")
        if action == "approve":
            if c.status != "draft":
                raise InvalidTransition("only draft clauses can be approved")
            c.status = "approved"
        else:
            if c.status == "retired":
                raise InvalidTransition("clause is already retired")
            c.status = "retired"
        c.updated_at = now_utc()
        audit_event(s, p, f"clause_library.{c.status}", "clause_library_item", c.id)
        return _clause_view(c)
