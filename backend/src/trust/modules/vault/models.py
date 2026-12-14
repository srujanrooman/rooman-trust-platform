"""SQLAlchemy models for the Vault module (schema owned by vault; no plaintext columns)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trust.shared.db import Base

VAULT_ITEM_KINDS = ("credential", "api_key", "certificate", "secret_note")
VAULT_ITEM_STATUSES = ("active", "archived")
VAULT_GRANT_LEVELS = ("reveal",)
VAULT_GRANT_STATUSES = ("requested", "active", "denied", "revoked", "expired")
VAULT_ACCESS_ACTIONS = (
    "created",
    "rotated",
    "reveal",
    "grant_requested",
    "grant_approved",
    "grant_denied",
    "direct_granted",
    "grant_revoked",
    "grant_expired",
    "archived",
)


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _tenant() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class VaultItem(Base):
    """Envelope-encrypted secret record. Never stores plaintext or exposes secrets in metadata."""

    __tablename__ = "vault_item"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_vault_item_id_tenant"),
        UniqueConstraint("tenant_id", "name", name="uq_vault_item_tenant_name"),
        CheckConstraint(
            "kind in ('credential','api_key','certificate','secret_note')",
            name="ck_vault_item_kind",
        ),
        CheckConstraint("status in ('active','archived')", name="ck_vault_item_status"),
        CheckConstraint("length(btrim(name)) > 0", name="ck_vault_item_name_nonempty"),
        CheckConstraint("enc_version = 1", name="ck_vault_item_enc_version"),
        CheckConstraint("octet_length(nonce) = 12", name="ck_vault_item_nonce_len"),
        CheckConstraint("octet_length(ciphertext) >= 16", name="ck_vault_item_ciphertext_len"),
        CheckConstraint("octet_length(wrapped_dek) >= 16", name="ck_vault_item_wrapped_dek_len"),
        CheckConstraint("length(btrim(key_ref)) > 0", name="ck_vault_item_key_ref_nonempty"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    kind: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    enc_version: Mapped[int] = mapped_column(SmallInteger, server_default="1")
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    key_ref: Mapped[str] = mapped_column(String(120))
    rotation_due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_rotated_at: Mapped[datetime] = _ts()
    secret_hmac: Mapped[str | None] = mapped_column(String(64), nullable=True)
    strength_score: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    is_weak: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    is_breached: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    breach_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    policy_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    rotation_adapter: Mapped[str | None] = mapped_column(String(40), nullable=True)
    rotation_target_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_reminder_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), server_default="active")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()

    grants: Mapped[list[VaultGrant]] = relationship(back_populates="item", viewonly=True)
    access_logs: Mapped[list[VaultAccessLog]] = relationship(back_populates="item", viewonly=True)

    def metadata_dict(self) -> dict[str, Any]:
        """Return strictly non-secret metadata (never ciphertext, nonce, wrapped_dek, or DEK)."""
        return {
            "id": str(self.id),
            "kind": self.kind,
            "name": self.name,
            "description": self.description,
            "tags": list(self.tags or []),
            "key_ref": self.key_ref,
            "enc_version": self.enc_version,
            "rotation_due_on": self.rotation_due_on.isoformat() if self.rotation_due_on else None,
            "last_rotated_at": self.last_rotated_at.isoformat(),
            "strength_score": self.strength_score,
            "is_weak": self.is_weak,
            "is_breached": self.is_breached,
            "breach_checked_at": (
                self.breach_checked_at.isoformat() if self.breach_checked_at else None
            ),
            "policy_id": str(self.policy_id) if self.policy_id else None,
            "rotation_adapter": self.rotation_adapter,
            "status": self.status,
            "created_by": str(self.created_by),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class VaultGrant(Base):
    """Time-boxed, revocable reveal grant bound to a VaultItem within the same tenant."""

    __tablename__ = "vault_grant"
    __table_args__ = (
        ForeignKeyConstraint(
            ["item_id", "tenant_id"],
            ["vault_item.id", "vault_item.tenant_id"],
            name="fk_vault_grant_item_tenant",
        ),
        CheckConstraint("grant_level in ('reveal')", name="ck_vault_grant_level"),
        CheckConstraint(
            "status in ('requested','active','denied','revoked','expired')",
            name="ck_vault_grant_status",
        ),
        CheckConstraint(
            "length(btrim(justification)) > 0",
            name="ck_vault_grant_justification_nonempty",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    principal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    grant_level: Mapped[str] = mapped_column(String(20), server_default="reveal")
    status: Mapped[str] = mapped_column(String(20), server_default="requested")
    justification: Mapped[str] = mapped_column(String(500))
    decision_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    requested_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _ts()

    item: Mapped[VaultItem] = relationship(back_populates="grants", viewonly=True)


class VaultAccessLog(Base):
    """Append-only audit trail of Vault item and grant lifecycle events."""

    __tablename__ = "vault_access_log"
    __table_args__ = (
        ForeignKeyConstraint(
            ["item_id", "tenant_id"],
            ["vault_item.id", "vault_item.tenant_id"],
            name="fk_vault_access_log_item_tenant",
        ),
        CheckConstraint(
            "action in ('created','rotated','reveal','grant_requested','grant_approved',"
            "'grant_denied','direct_granted','grant_revoked','grant_expired','archived')",
            name="ck_vault_access_log_action",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    actor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(30))
    justification: Mapped[str | None] = mapped_column(String(500), nullable=True)
    occurred_at: Mapped[datetime] = _ts()

    item: Mapped[VaultItem] = relationship(back_populates="access_logs", viewonly=True)


class VaultPasswordPolicy(Base):
    __tablename__ = "vault_password_policy"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    name: Mapped[str] = mapped_column(String(120))
    is_default: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    min_length: Mapped[int] = mapped_column(SmallInteger, server_default="12")
    max_length: Mapped[int] = mapped_column(SmallInteger, server_default="128")
    require_upper: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    require_lower: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    require_digit: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    require_symbol: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    max_age_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    forbid_reuse: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    check_breach: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class VaultItemVersion(Base):
    __tablename__ = "vault_item_version"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    version_no: Mapped[int] = mapped_column(Integer)
    enc_version: Mapped[int] = mapped_column(SmallInteger, server_default="1")
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    key_ref: Mapped[str] = mapped_column(String(120))
    strength_score: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts()


class VaultRotationJob(Base):
    __tablename__ = "vault_rotation_job"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    adapter: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(24), server_default="pending")
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    triggered_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
