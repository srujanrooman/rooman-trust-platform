"""SQLAlchemy ORM models for `trust.modules.trust_ai`."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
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
    return mapped_column(UUID(as_uuid=True))


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class PromptTemplate(Base):
    __tablename__ = "prompt_template"
    __table_args__ = (
        UniqueConstraint("task_key", "version", name="uq_prompt_template_task_version"),
    )

    id: Mapped[uuid.UUID] = _id()
    task_key: Mapped[str] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(Integer)
    system_prompt: Mapped[str] = mapped_column(Text)
    user_template: Mapped[str] = mapped_column(Text)
    output_schema_version: Mapped[str] = mapped_column(String(40))
    body_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    created_at: Mapped[datetime] = _ts()


class AiJob(Base):
    __tablename__ = "ai_job"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_ai_job_tenant_idempotency"),
        UniqueConstraint("id", "tenant_id", name="uq_ai_job_id_tenant"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    task_key: Mapped[str] = mapped_column(String(80))
    task_version: Mapped[int] = mapped_column(Integer, server_default="1")
    prompt_template_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prompt_template.id"), nullable=True
    )
    prompt_body_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    subject_module: Mapped[str] = mapped_column(String(40))
    subject_kind: Mapped[str] = mapped_column(String(40))
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    source_document_ids: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    requested_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    requested_by_kind: Mapped[str] = mapped_column(String(20), server_default="human")
    requested_by_user_kind: Mapped[str] = mapped_column(String(20), server_default="internal")
    requested_by_vendor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    routing_policy: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(30), server_default="queued")
    idempotency_key: Mapped[str] = mapped_column(String(120))
    locked_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempt_count: Mapped[int] = mapped_column(Integer, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = _ts()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AiResult(Base):
    __tablename__ = "ai_result"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id", "tenant_id"],
            ["ai_job.id", "ai_job.tenant_id"],
            name="fk_ai_result_job_tenant",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_ai_result_id_tenant"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    output_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    validation_status: Mapped[str] = mapped_column(String(20))
    human_review_status: Mapped[str] = mapped_column(String(20), server_default="pending")
    apply_status: Mapped[str] = mapped_column(String(20), server_default="not_applicable")
    apply_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provenance_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _ts()


class AiReview(Base):
    __tablename__ = "ai_review"
    __table_args__ = (
        ForeignKeyConstraint(
            ["result_id", "tenant_id"],
            ["ai_result.id", "ai_result.tenant_id"],
            name="fk_ai_review_result_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    result_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    reviewer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    decision: Mapped[str] = mapped_column(String(20))
    edited_output_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AiQuotaCounter(Base):
    __tablename__ = "ai_quota_counter"
    __table_args__ = (
        UniqueConstraint("tenant_id", "period_key", name="uq_ai_quota_tenant_period"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    period_key: Mapped[str] = mapped_column(String(16))
    jobs_reserved: Mapped[int] = mapped_column(Integer, server_default="0")
    tokens_reserved: Mapped[int] = mapped_column(BigInteger, server_default="0")
    jobs_limit: Mapped[int] = mapped_column(Integer)
    tokens_limit: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = _ts()


class AiUsageLedger(Base):
    __tablename__ = "ai_usage_ledger"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id", "tenant_id"],
            ["ai_job.id", "ai_job.tenant_id"],
            name="fk_ai_usage_ledger_job_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    provider_id: Mapped[str] = mapped_column(String(60))
    model_id: Mapped[str] = mapped_column(String(120))
    input_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default="0")
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
