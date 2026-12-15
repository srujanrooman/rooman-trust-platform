"""Notification Center service — user-facing notifications with preferences and delivery tracking."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.notifications.models import (
    Notification,
    NotificationDelivery,
    NotificationPreference,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed


def _now() -> datetime:
    return datetime.now(UTC)


def _audit(
    s: Session,
    p: Principal,
    action: str,
    resource_id: uuid.UUID,
    metadata: dict[str, Any] | None = None,
) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        actor_kind=p.kind,
        action=action,
        resource_kind="notification",
        resource_id=resource_id,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=metadata or {},
    )


def _require_permission(p: Principal, perm: str) -> None:
    authorize(p, perm)


# --- Notification CRUD ---


def create_notification(
    ctx: PlatformContext,
    p: Principal,
    *,
    user_id: uuid.UUID,
    title: str,
    body: str,
    kind: str = "info",
    action_url: str | None = None,
    action_label: str | None = None,
    source_module: str | None = None,
    source_event_id: uuid.UUID | None = None,
    expires_at: datetime | None = None,
) -> dict[str, Any]:
    """Create a notification for a user. Requires document.write (or tenant.admin)."""
    _require_permission(p, "document.write")
    clean_title = title.strip()
    if not clean_title:
        raise ValidationFailed("notification title is required")
    if len(clean_title) > 200:
        raise ValidationFailed("notification title must be at most 200 characters")
    if len(body) > 5000:
        raise ValidationFailed("notification body must be at most 5000 characters")
    if kind not in ("info", "warning", "error", "success", "system"):
        raise ValidationFailed(f"unsupported notification kind '{kind}'")

    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        n = Notification(
            id=uuid.uuid4(),
            tenant_id=p.tenant_id,
            user_id=user_id,
            title=clean_title,
            body=body,
            kind=kind,
            status="unread",
            action_url=action_url,
            action_label=action_label,
            source_module=source_module,
            source_event_id=source_event_id,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        s.add(n)
        s.flush()
        notification_id = n.id
        _audit(
            s,
            p,
            "notification.created",
            notification_id,
            {"user_id": str(user_id), "kind": kind, "title": clean_title},
        )
        return _notification_view(n)


def list_notifications(
    ctx: PlatformContext,
    p: Principal,
    *,
    status: str | None = None,
    kind: str | None = None,
    limit: int = 50,
    offset: int = 0,
    include_read: bool = True,
) -> dict[str, Any]:
    """List notifications for the current user. No special permission required (own notifications only)."""
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(Notification).where(Notification.user_id == p.user_id)
        if status:
            stmt = stmt.where(Notification.status == status)
        if kind:
            stmt = stmt.where(Notification.kind == kind)
        if not include_read:
            stmt = stmt.where(Notification.status == "unread")
        stmt = stmt.where((Notification.expires_at.is_(None)) | (Notification.expires_at > _now()))
        stmt = stmt.order_by(Notification.created_at.desc()).offset(offset).limit(min(limit, 200))
        rows = s.scalars(stmt).all()
        return {
            "items": [_notification_view(n) for n in rows],
            "limit": min(limit, 200),
            "offset": offset,
        }


def get_notification(
    ctx: PlatformContext, p: Principal, notification_id: uuid.UUID
) -> dict[str, Any]:
    """Get a single notification."""
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        n = s.get(Notification, notification_id)
        if n is None or n.user_id != p.user_id:
            raise NotFound("notification not found")
        return _notification_view(n)


def mark_read(ctx: PlatformContext, p: Principal, notification_id: uuid.UUID) -> dict[str, Any]:
    """Mark a notification as read."""
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        n = s.get(Notification, notification_id)
        if n is None or n.user_id != p.user_id:
            raise NotFound("notification not found")
        if n.status == "read":
            return _notification_view(n)
        n.status = "read"
        n.read_at = _now()
        n.read_by = p.user_id
        n.updated_at = n.read_at
        _audit(
            s,
            p,
            "notification.read",
            notification_id,
            {"user_id": str(p.user_id)},
        )
        return _notification_view(n)


def mark_all_read(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    """Mark all unread notifications for the current user as read."""
    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(Notification).where(
                Notification.user_id == p.user_id,
                Notification.status == "unread",
                (Notification.expires_at.is_(None)) | (Notification.expires_at > now),
            )
        ).all()
        for n in rows:
            n.status = "read"
            n.read_at = now
            n.read_by = p.user_id
            n.updated_at = now
        _audit(
            s,
            p,
            "notification.read_all",
            uuid.uuid4(),
            {"user_id": str(p.user_id), "count": len(rows)},
        )
        return {"marked_read": len(rows)}


def delete_notification(
    ctx: PlatformContext, p: Principal, notification_id: uuid.UUID
) -> dict[str, Any]:
    """Delete (permanently remove) a notification."""
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        n = s.get(Notification, notification_id)
        if n is None or n.user_id != p.user_id:
            raise NotFound("notification not found")
        s.delete(n)
        _audit(
            s,
            p,
            "notification.deleted",
            notification_id,
            {"user_id": str(p.user_id)},
        )
        return {"deleted": True}


def get_unread_count(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    """Return the count of unread notifications for the current user."""
    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(Notification.id).where(
                Notification.user_id == p.user_id,
                Notification.status == "unread",
                (Notification.expires_at.is_(None)) | (Notification.expires_at > now),
            )
        ).all()
        return {"unread_count": len(rows)}


# --- Preferences ---


def list_preferences(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    """List notification preferences for the current user."""
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(NotificationPreference)
            .where(NotificationPreference.user_id == p.user_id)
            .order_by(NotificationPreference.kind.asc())
        ).all()
        return [r.to_dict() for r in rows]


def upsert_preference(
    ctx: PlatformContext,
    p: Principal,
    *,
    kind: str,
    enabled: bool | None = None,
    email_enabled: bool | None = None,
    in_app_enabled: bool | None = None,
) -> dict[str, Any]:
    """Create or update a notification preference."""
    valid_kinds = ("info", "warning", "error", "success", "system")
    if kind not in valid_kinds:
        raise ValidationFailed(f"unsupported notification kind '{kind}'")
    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        pref = s.scalar(
            select(NotificationPreference).where(
                NotificationPreference.user_id == p.user_id,
                NotificationPreference.kind == kind,
            )
        )
        if pref is None:
            pref = NotificationPreference(
                tenant_id=p.tenant_id,
                user_id=p.user_id,
                kind=kind,
                enabled=enabled if enabled is not None else True,
                email_enabled=email_enabled if email_enabled is not None else False,
                in_app_enabled=in_app_enabled if in_app_enabled is not None else True,
                created_at=now,
                updated_at=now,
            )
            s.add(pref)
        else:
            if enabled is not None:
                pref.enabled = enabled
            if email_enabled is not None:
                pref.email_enabled = email_enabled
            if in_app_enabled is not None:
                pref.in_app_enabled = in_app_enabled
            pref.updated_at = now
        s.flush()
        return pref.to_dict()


def delete_preference(ctx: PlatformContext, p: Principal, kind: str) -> dict[str, Any]:
    """Delete a notification preference."""
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        pref = s.scalar(
            select(NotificationPreference).where(
                NotificationPreference.user_id == p.user_id,
                NotificationPreference.kind == kind,
            )
        )
        if pref is None:
            raise NotFound("notification preference not found")
        s.delete(pref)
        _audit(
            s,
            p,
            "notification.preference_deleted",
            pref.id,
            {"kind": kind},
        )
        return {"deleted": True}


# --- Delivery tracking ---


def list_deliveries(
    ctx: PlatformContext,
    p: Principal,
    *,
    notification_id: uuid.UUID | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """List delivery records for a notification (or all for the tenant if admin)."""
    _require_permission(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(NotificationDelivery)
        if notification_id is not None:
            stmt = stmt.where(NotificationDelivery.notification_id == notification_id)
        stmt = stmt.order_by(NotificationDelivery.created_at.desc()).limit(min(limit, 200))
        rows = s.scalars(stmt).all()
        return {"items": [r.to_dict() for r in rows]}


# --- Internal helper ---


def _notification_view(n: Notification) -> dict[str, Any]:
    return n.to_dict()
