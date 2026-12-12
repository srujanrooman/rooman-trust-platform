"""Tenant-scoped mobile/desktop device registration, listing, and remote revocation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UniqueConstraint, func, select, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.identity.models import AuthSession
from trust.platform.security_audit.service import record_security_event
from trust.shared.db import Base, tenant_session
from trust.shared.errors import Forbidden, NotFound, ValidationFailed

ALLOWED_PLATFORMS = frozenset({"android", "ios", "windows", "macos", "linux"})


def _now() -> datetime:
    return datetime.now(UTC)


class UserDevice(Base):
    __tablename__ = "user_device"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "device_fingerprint", name="uq_user_device_fp"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("app_user.id"))
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("auth_session.id", ondelete="SET NULL"), nullable=True
    )
    device_name: Mapped[str] = mapped_column(String(120))
    platform: Mapped[str] = mapped_column(String(24))
    device_fingerprint: Mapped[str] = mapped_column(String(128))
    app_version: Mapped[str] = mapped_column(String(40), server_default="1.0.0")
    biometric_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "user_id": str(self.user_id),
            "session_id": str(self.session_id) if self.session_id else None,
            "device_name": self.device_name,
            "platform": self.platform,
            "device_fingerprint": self.device_fingerprint,
            "app_version": self.app_version,
            "biometric_enabled": self.biometric_enabled,
            "last_active_at": self.last_active_at.isoformat(),
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
            "created_at": self.created_at.isoformat(),
        }


def register_device(
    ctx: PlatformContext,
    p: Principal,
    *,
    device_name: str,
    platform: str,
    device_fingerprint: str,
    app_version: str = "1.0.0",
    biometric_enabled: bool = False,
) -> dict[str, Any]:
    plat = platform.strip().lower()
    if plat not in ALLOWED_PLATFORMS:
        raise ValidationFailed(f"unsupported device platform '{platform}'")
    fp = device_fingerprint.strip()
    if len(fp) < 8:
        raise ValidationFailed("device_fingerprint must be at least 8 characters")
    now = _now()

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        dev = s.scalar(
            select(UserDevice).where(
                UserDevice.user_id == p.user_id, UserDevice.device_fingerprint == fp
            )
        )
        if dev is None:
            dev = UserDevice(
                tenant_id=p.tenant_id,
                user_id=p.user_id,
                session_id=p.session_id,
                device_name=device_name.strip()[:120],
                platform=plat,
                device_fingerprint=fp[:128],
                app_version=app_version.strip()[:40],
                biometric_enabled=biometric_enabled,
                last_active_at=now,
            )
            s.add(dev)
        else:
            dev.device_name = device_name.strip()[:120]
            dev.platform = plat
            dev.app_version = app_version.strip()[:40]
            dev.biometric_enabled = biometric_enabled
            dev.session_id = p.session_id
            dev.revoked_at = None
            dev.revoked_by = None
            dev.last_active_at = now
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="device.registered",
            resource_kind="user_device",
            resource_id=dev.id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"platform": plat, "device_name": dev.device_name},
        )
        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="device",
            action="device.registered",
            severity="info",
            resource_kind="user_device",
            resource_id=str(dev.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"platform": plat, "device_name": dev.device_name},
        )
        return dev.to_dict()


def list_devices(
    ctx: PlatformContext,
    p: Principal,
    *,
    all_tenant: bool = False,
) -> dict[str, Any]:
    if all_tenant:
        authorize(p, "user.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        q = select(UserDevice).order_by(UserDevice.last_active_at.desc())
        if not all_tenant:
            q = q.where(UserDevice.user_id == p.user_id)
        rows = s.scalars(q).all()
        return {"items": [r.to_dict() for r in rows]}


def revoke_device(
    ctx: PlatformContext,
    p: Principal,
    device_id: uuid.UUID,
) -> dict[str, Any]:
    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        dev = s.get(UserDevice, device_id)
        if dev is None:
            raise NotFound("device not found")
        if dev.user_id != p.user_id and "user.manage" not in p.permissions:
            raise Forbidden("cannot revoke another user's device")
        dev.revoked_at = now
        dev.revoked_by = p.user_id
        if dev.session_id is not None:
            sess = s.get(AuthSession, dev.session_id)
            if sess is not None and sess.revoked_at is None:
                sess.revoked_at = now
                sess.revoked_reason = "device_revoked"
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="device.revoked",
            resource_kind="user_device",
            resource_id=dev.id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"platform": dev.platform, "device_name": dev.device_name},
        )
        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="device",
            action="device.revoked",
            severity="medium",
            resource_kind="user_device",
            resource_id=str(dev.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"platform": dev.platform, "device_name": dev.device_name},
        )
        return {"id": str(dev.id), "revoked": True}
