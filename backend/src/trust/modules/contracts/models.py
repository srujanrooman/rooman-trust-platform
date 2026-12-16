"""SQLAlchemy models for the Contracts module (schema owned by contracts)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.shared.db import Base


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _tenant() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class VendorEligibilityCache(Base):
    """Local projection of vendor onboarding status consumed from `vendor.onboarding.*` events."""

    __tablename__ = "vendor_eligibility_cache"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    vendor_status: Mapped[str] = mapped_column(String(30))
    last_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = _ts()


class ContractTemplate(Base):
    __tablename__ = "contract_template"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    name: Mapped[str] = mapped_column(String(200))
    contract_type: Mapped[str] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    body_template: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    version_no: Mapped[int] = mapped_column(Integer, server_default="1")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    variables_schema: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class ClauseLibraryItem(Base):
    __tablename__ = "clause_library_item"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    key: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(60))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    version_no: Mapped[int] = mapped_column(Integer, server_default="1")
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class Contract(Base):
    __tablename__ = "contract"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    vendor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    title: Mapped[str] = mapped_column(String(300))
    contract_type: Mapped[str] = mapped_column(String(40))
    template_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    parent_contract_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    relationship_kind: Mapped[str] = mapped_column(String(20), server_default="original")
    status: Mapped[str] = mapped_column(String(30), server_default="draft")
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    value_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    value_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    start_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    renewal_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    notice_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    current_version_no: Mapped[int] = mapped_column(Integer, server_default="1")
    vendor_status_flag: Mapped[str] = mapped_column(String(20), server_default="active")
    status_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    custom_fields: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    auto_renew: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    auto_renew_term_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extension_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_value_delta: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    actual_value_delta: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class ContractVersion(Base):
    __tablename__ = "contract_version"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    version_no: Mapped[int] = mapped_column(Integer)
    body_text: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    rich_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    restored_from_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    is_autosave: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    document_filename: Mapped[str | None] = mapped_column(String(150), nullable=True)
    document_content_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    document_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    document_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    document_status: Mapped[str] = mapped_column(String(20), server_default="none")
    scan_result: Mapped[str | None] = mapped_column(String(200), nullable=True)
    analysis_status: Mapped[str] = mapped_column(String(20), server_default="pending")
    frozen: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts()


class ContractParty(Base):
    __tablename__ = "contract_party"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    party_kind: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    role_label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


class ContractClause(Base):
    __tablename__ = "contract_clause"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    clause_library_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    clause_type: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(30), server_default="human")
    status: Mapped[str] = mapped_column(String(20), server_default="active")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts()


class ContractComment(Base):
    __tablename__ = "contract_comment"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    contract_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    author_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    body: Mapped[str] = mapped_column(String(2000))
    parent_comment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    is_external: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    external_author_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    resolved: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _ts()


class ContractApproval(Base):
    __tablename__ = "contract_approval"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    contract_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    stage_no: Mapped[int] = mapped_column(Integer)
    stage_name: Mapped[str] = mapped_column(String(100))
    required_role: Mapped[str] = mapped_column(String(80))
    approval_mode: Mapped[str] = mapped_column(String(20), server_default="sequential")
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    approver_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    delegated_to_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    delegated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    delegated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reminder_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    comment: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _ts()


class SignatureRequest(Base):
    __tablename__ = "signature_request"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    contract_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    provider: Mapped[str] = mapped_column(String(40))
    provider_envelope_id: Mapped[str] = mapped_column(String(120))
    signing_order: Mapped[str] = mapped_column(String(20), server_default="parallel")
    status: Mapped[str] = mapped_column(String(30), server_default="pending")
    signers: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    evidence_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence_storage_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    signed_document_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_callback_nonce: Mapped[str | None] = mapped_column(String(128), nullable=True)
    initiated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    initiated_at: Mapped[datetime] = _ts()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ContractObligation(Base):
    __tablename__ = "contract_obligation"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    due_on: Mapped[date] = mapped_column(Date)
    recurrence: Mapped[str] = mapped_column(String(20), server_default="once")
    status: Mapped[str] = mapped_column(String(20), server_default="open")
    evidence_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    evidence_storage_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    evidence_filename: Mapped[str | None] = mapped_column(String(150), nullable=True)
    evidence_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_occurrence_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    completed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reminder_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class ContractAiSuggestion(Base):
    __tablename__ = "contract_ai_suggestion"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    contract_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(40))
    clause_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    value: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    severity: Mapped[str] = mapped_column(String(10), server_default="info")
    confidence: Mapped[float] = mapped_column(Float)
    evidence: Mapped[str | None] = mapped_column(String(300), nullable=True)
    method: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _ts()


class ContractRedline(Base):
    __tablename__ = "contract_redline"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    contract_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    author_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    is_external: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    external_author_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    section_label: Mapped[str] = mapped_column(String(120), server_default="Body")
    original_text: Mapped[str] = mapped_column(Text)
    proposed_text: Mapped[str] = mapped_column(Text)
    rationale: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _ts()


class ContractShareLink(Base):
    __tablename__ = "contract_share_link"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    token_hash: Mapped[str] = mapped_column(String(64))
    recipient_email: Mapped[str] = mapped_column(String(320))
    recipient_name: Mapped[str] = mapped_column(String(200))
    permission: Mapped[str] = mapped_column(String(20), server_default="comment")
    password_hash: Mapped[str | None] = mapped_column(String(256), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    last_accessed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    access_count: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = _ts()


class ContractCollaborator(Base):
    __tablename__ = "contract_collaborator"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    role: Mapped[str] = mapped_column(String(20), server_default="reviewer")
    assigned_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts()


class ContractNotification(Base):
    __tablename__ = "contract_notification"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    contract_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    kind: Mapped[str] = mapped_column(String(50))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(2000))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = _ts()


class ContractNotificationPreference(Base):
    __tablename__ = "contract_notification_preference"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    email_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    in_app_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    renewal_days_before: Mapped[int] = mapped_column(Integer, server_default="30")
    obligation_days_before: Mapped[int] = mapped_column(Integer, server_default="7")
    approval_reminders: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    updated_at: Mapped[datetime] = _ts()


class ContractNegotiationRound(Base):
    """A negotiation round groups redlines and comments exchanged with a counterparty."""

    __tablename__ = "contract_negotiation_round"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    round_no: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), server_default="open")
    initiated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    initiated_by_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    summary: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()
