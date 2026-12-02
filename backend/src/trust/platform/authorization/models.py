from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, PrimaryKeyConstraint, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.shared.db import Base


class Permission(Base):
    __tablename__ = "permission"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    description: Mapped[str] = mapped_column(String(200))


class Role(Base):
    """System roles have tenant_id NULL (visible to all tenants, immutable at runtime)."""

    __tablename__ = "role"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_role_tenant_key"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenant.id"), nullable=True
    )
    key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(120))


class RolePermission(Base):
    __tablename__ = "role_permission"
    __table_args__ = (PrimaryKeyConstraint("role_id", "permission_key", name="pk_role_permission"),)

    role_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("role.id"))
    permission_key: Mapped[str] = mapped_column(String(80), ForeignKey("permission.key"))


class MembershipRole(Base):
    __tablename__ = "membership_role"
    __table_args__ = (PrimaryKeyConstraint("membership_id", "role_id", name="pk_membership_role"),)

    membership_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("membership.id")
    )
    role_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("role.id"))
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
