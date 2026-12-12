from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.shared.db import Base


class ScimToken(Base):
    __tablename__ = "scim_token"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
    name: Mapped[str] = mapped_column(String(120))
    token_prefix: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(80)))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("app_user.id"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "token_prefix": self.token_prefix,
            "scopes": list(self.scopes or []),
            "created_by": str(self.created_by),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "last_used_at": self.last_used_at.isoformat() if self.last_used_at else None,
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
            "created_at": self.created_at.isoformat(),
        }


class ScimUserMapping(Base):
    __tablename__ = "scim_user_mapping"
    __table_args__ = (
        UniqueConstraint("tenant_id", "external_id", name="uq_scim_user_external"),
        UniqueConstraint("tenant_id", "user_id", name="uq_scim_user_tenant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("app_user.id"))
    external_id: Mapped[str] = mapped_column(String(255))
    user_name: Mapped[str] = mapped_column(String(320))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    meta_json: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VaultGroup(Base):
    __tablename__ = "vault_group"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_vault_group_name"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source: Mapped[str] = mapped_column(String(30), server_default="local")
    role_keys: Mapped[list[str]] = mapped_column(
        ARRAY(String(80)), server_default=text("'{}'::varchar[]")
    )
    policy_json: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VaultGroupMember(Base):
    __tablename__ = "vault_group_member"
    __table_args__ = (UniqueConstraint("group_id", "membership_id", name="uq_vault_group_member"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_group.id", ondelete="CASCADE")
    )
    membership_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("membership.id", ondelete="CASCADE")
    )
    added_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VaultGroupItemShare(Base):
    __tablename__ = "vault_group_item_share"
    __table_args__ = (UniqueConstraint("group_id", "item_id", name="uq_vault_group_item_share"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_group.id", ondelete="CASCADE")
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_item.id", ondelete="CASCADE")
    )
    access_level: Mapped[str] = mapped_column(String(30), server_default="read_meta")
    granted_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DirectoryConnection(Base):
    __tablename__ = "directory_connection"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_directory_connection_name"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
    name: Mapped[str] = mapped_column(String(120))
    provider_type: Mapped[str] = mapped_column(String(40))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer, server_default="636")
    use_tls: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    verify_tls_cert: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    ca_cert_pem: Mapped[str | None] = mapped_column(Text, nullable=True)
    bind_dn: Mapped[str] = mapped_column(String(320))
    base_dn: Mapped[str] = mapped_column(String(320))
    user_filter: Mapped[str] = mapped_column(String(255), server_default="(objectClass=person)")
    group_filter: Mapped[str] = mapped_column(
        String(255), server_default="(objectClass=groupOfNames)"
    )
    group_role_mapping: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    conflict_resolution: Mapped[str] = mapped_column(String(30), server_default="directory_wins")
    sync_interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    enc_version: Mapped[int] = mapped_column(SmallInteger, server_default="1")
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    key_ref: Mapped[str] = mapped_column(String(120))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def metadata_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "provider_type": self.provider_type,
            "host": self.host,
            "port": self.port,
            "use_tls": self.use_tls,
            "verify_tls_cert": self.verify_tls_cert,
            "has_ca_cert": bool(self.ca_cert_pem),
            "bind_dn": self.bind_dn,
            "base_dn": self.base_dn,
            "user_filter": self.user_filter,
            "group_filter": self.group_filter,
            "group_role_mapping": dict(self.group_role_mapping or {}),
            "conflict_resolution": self.conflict_resolution,
            "sync_interval_minutes": self.sync_interval_minutes,
            "enabled": self.enabled,
            "last_sync_at": self.last_sync_at.isoformat() if self.last_sync_at else None,
            "last_sync_status": self.last_sync_status,
            "key_ref": self.key_ref,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class DirectorySyncRun(Base):
    __tablename__ = "directory_sync_run"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("directory_connection.id", ondelete="CASCADE")
    )
    trigger_mode: Mapped[str] = mapped_column(String(20), server_default="manual")
    status: Mapped[str] = mapped_column(String(30), server_default="running")
    users_created: Mapped[int] = mapped_column(Integer, server_default="0")
    users_updated: Mapped[int] = mapped_column(Integer, server_default="0")
    users_suspended: Mapped[int] = mapped_column(Integer, server_default="0")
    groups_synced: Mapped[int] = mapped_column(Integer, server_default="0")
    conflicts_resolved: Mapped[int] = mapped_column(Integer, server_default="0")
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "connection_id": str(self.connection_id),
            "trigger_mode": self.trigger_mode,
            "status": self.status,
            "users_created": self.users_created,
            "users_updated": self.users_updated,
            "users_suspended": self.users_suspended,
            "groups_synced": self.groups_synced,
            "conflicts_resolved": self.conflicts_resolved,
            "error_message": self.error_message,
            "details": dict(self.details_json or {}),
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }
