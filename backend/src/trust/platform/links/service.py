"""Create, verify, remove and list entity links.

Rules:
- A link needs ``link.manage`` plus the read permission of *both* ends; listing hides any
  counterpart the caller may not read, so links never leak the existence of records.
- Human-created links are verified immediately. A link proposed by an AI principal stays
  unverified until a human holding ``link.verify`` confirms it.
- Removal is soft (the row is kept for the audit trail).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.links.models import EntityLink
from trust.platform.links.registry import ENTITY_TYPES, RELATIONS, EntityType
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

MAX_LIST = 500


def _now() -> datetime:
    return datetime.now(UTC)


def _guard(p: Principal, permission: str) -> None:
    if p.user_kind == "external":
        raise Forbidden("External users cannot use entity links")
    authorize(p, permission)


def _etype(key: str) -> EntityType:
    et = ENTITY_TYPES.get(key)
    if et is None:
        raise ValidationFailed(f"unknown entity type: {key}")
    return et


def _require_visible(p: Principal, et: EntityType) -> None:
    if et.read_permission not in p.permissions:
        raise Forbidden("missing permission", required=et.read_permission)


def _exists(s: Session, p: Principal, et: EntityType, entity_id: uuid.UUID) -> bool:
    # ``et.table`` comes from the static registry; the id and tenant are bound parameters.
    row = s.execute(
        text(f"SELECT 1 FROM {et.table} WHERE id = :i AND tenant_id = :t"),  # noqa: S608
        {"i": entity_id, "t": p.tenant_id},
    ).first()
    return row is not None


def _audit(s: Session, p: Principal, action: str, rid: uuid.UUID, meta: dict[str, Any]) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        actor_kind=p.kind,
        action=action,
        resource_kind="entity_link",
        resource_id=rid,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=meta,
    )


def _view(row: EntityLink) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "from": {"type": row.from_type, "id": str(row.from_id)},
        "to": {"type": row.to_type, "id": str(row.to_id)},
        "relation": row.relation,
        "origin": row.origin,
        "confidence": row.confidence,
        "note": row.note,
        "verified": row.verified_at is not None,
        "verified_by": str(row.verified_by) if row.verified_by else None,
        "verified_at": row.verified_at.isoformat() if row.verified_at else None,
        "created_by": str(row.created_by),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def describe_types(p: Principal) -> dict[str, Any]:
    _guard(p, "link.read")
    return {
        "entity_types": [
            {"key": t.key, "label": t.label, "visible": t.read_permission in p.permissions}
            for t in ENTITY_TYPES.values()
        ],
        "relations": [
            {"key": k, "label": label, "symmetric": sym} for k, (label, sym) in RELATIONS.items()
        ],
    }


def create_link(
    ctx: PlatformContext,
    p: Principal,
    *,
    from_type: str,
    from_id: uuid.UUID,
    to_type: str,
    to_id: uuid.UUID,
    relation: str,
    note: str | None = None,
    confidence: float | None = None,
) -> dict[str, Any]:
    _guard(p, "link.manage")
    f_et, t_et = _etype(from_type), _etype(to_type)
    if relation not in RELATIONS:
        raise ValidationFailed(f"unknown relation: {relation}")
    if (from_type, from_id) == (to_type, to_id):
        raise ValidationFailed("an entity cannot be linked to itself")
    if confidence is not None and not 0.0 <= confidence <= 1.0:
        raise ValidationFailed("confidence must be between 0 and 1")
    _require_visible(p, f_et)
    _require_visible(p, t_et)
    if RELATIONS[relation][1] and (to_type, str(to_id)) < (from_type, str(from_id)):
        from_type, from_id, to_type, to_id = to_type, to_id, from_type, from_id
        f_et, t_et = t_et, f_et
    origin = "ai" if p.kind == "ai" else "human"
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        for et, eid in ((f_et, from_id), (t_et, to_id)):
            if not _exists(s, p, et, eid):
                raise NotFound(f"{et.key} not found")
        dup = s.scalar(
            select(EntityLink.id).where(
                EntityLink.tenant_id == p.tenant_id,
                EntityLink.from_type == from_type,
                EntityLink.from_id == from_id,
                EntityLink.to_type == to_type,
                EntityLink.to_id == to_id,
                EntityLink.relation == relation,
                EntityLink.removed_at.is_(None),
            )
        )
        if dup is not None:
            raise Conflict("this link already exists")
        now = _now()
        row = EntityLink(
            tenant_id=p.tenant_id,
            from_type=from_type,
            from_id=from_id,
            to_type=to_type,
            to_id=to_id,
            relation=relation,
            origin=origin,
            confidence=confidence if origin == "ai" else None,
            note=note.strip()[:500] if note and note.strip() else None,
            created_by=p.user_id,
            verified_by=p.user_id if origin == "human" else None,
            verified_at=now if origin == "human" else None,
        )
        s.add(row)
        try:
            s.flush()
        except IntegrityError as exc:
            raise Conflict("this link already exists") from exc
        _audit(
            s,
            p,
            "link.created",
            row.id,
            {"from_type": from_type, "to_type": to_type, "relation": relation, "origin": origin},
        )
        return _view(row)


def verify_link(ctx: PlatformContext, p: Principal, link_id: uuid.UUID) -> dict[str, Any]:
    _guard(p, "link.verify")  # human only
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = _load(s, p, link_id, for_update=True)
        for key in (row.from_type, row.to_type):
            _require_visible(p, _etype(key))
        if row.verified_at is not None:
            raise Conflict("link is already verified")
        row.verified_by, row.verified_at = p.user_id, _now()
        _audit(s, p, "link.verified", row.id, {"origin": row.origin, "relation": row.relation})
        return _view(row)


def remove_link(ctx: PlatformContext, p: Principal, link_id: uuid.UUID) -> dict[str, Any]:
    _guard(p, "link.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = _load(s, p, link_id, for_update=True)
        for key in (row.from_type, row.to_type):
            _require_visible(p, _etype(key))
        row.removed_by, row.removed_at = p.user_id, _now()
        _audit(s, p, "link.removed", row.id, {"origin": row.origin, "relation": row.relation})
        return _view(row)


def _load(s: Session, p: Principal, link_id: uuid.UUID, *, for_update: bool = False) -> EntityLink:
    stmt = select(EntityLink).where(
        EntityLink.id == link_id,
        EntityLink.tenant_id == p.tenant_id,
        EntityLink.removed_at.is_(None),
    )
    if for_update:
        stmt = stmt.with_for_update()
    row = s.scalar(stmt)
    if row is None:
        raise NotFound("link not found")
    return row


def list_links(
    ctx: PlatformContext,
    p: Principal,
    *,
    entity_type: str,
    entity_id: uuid.UUID,
    relation: str | None = None,
    verified_only: bool = False,
) -> list[dict[str, Any]]:
    _guard(p, "link.read")
    et = _etype(entity_type)
    _require_visible(p, et)
    if relation is not None and relation not in RELATIONS:
        raise ValidationFailed(f"unknown relation: {relation}")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        if not _exists(s, p, et, entity_id):
            raise NotFound(f"{et.key} not found")
        stmt = (
            select(EntityLink)
            .where(
                EntityLink.tenant_id == p.tenant_id,
                EntityLink.removed_at.is_(None),
                or_(
                    (EntityLink.from_type == entity_type) & (EntityLink.from_id == entity_id),
                    (EntityLink.to_type == entity_type) & (EntityLink.to_id == entity_id),
                ),
            )
            .order_by(EntityLink.created_at.desc())
            .limit(MAX_LIST)
        )
        if relation is not None:
            stmt = stmt.where(EntityLink.relation == relation)
        if verified_only:
            stmt = stmt.where(EntityLink.verified_at.is_not(None))
        items: list[dict[str, Any]] = []
        for row in s.scalars(stmt):
            outgoing = row.from_type == entity_type and row.from_id == entity_id
            other_type, other_id = (
                (row.to_type, row.to_id) if outgoing else (row.from_type, row.from_id)
            )
            other = ENTITY_TYPES.get(other_type)
            if other is None or other.read_permission not in p.permissions:
                continue  # never reveal records the caller may not read
            view = _view(row)
            view["direction"] = "out" if outgoing else "in"
            view["other"] = {"type": other_type, "id": str(other_id)}
            items.append(view)
        return items
