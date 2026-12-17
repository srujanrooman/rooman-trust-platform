"""ORM models and the transparency envelope for AI action plans."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.shared.db import Base


class AiPlan(Base):
    __tablename__ = "ai_plan"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    title: Mapped[str] = mapped_column(String(200))
    goal: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="proposed")
    proposed_by_kind: Mapped[str] = mapped_column(String(10), server_default="human")
    agent_key: Mapped[str | None] = mapped_column(String(80))
    requested_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(String(1000))
    source_job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    envelope: Mapped[dict[str, Any]] = mapped_column(JSONB)
    correlation_id: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AiPlanStep(Base):
    __tablename__ = "ai_plan_step"
    __table_args__ = (UniqueConstraint("plan_id", "seq", name="uq_ai_plan_step_seq"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    seq: Mapped[int] = mapped_column(Integer)
    tool_key: Mapped[str] = mapped_column(String(80))
    tier: Mapped[int] = mapped_column(Integer)
    args: Mapped[dict[str, Any]] = mapped_column(JSONB)
    rationale: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(String(1000))
    verified: Mapped[bool] = mapped_column(Boolean, server_default="false")
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AiPlanEvent(Base):
    __tablename__ = "ai_plan_event"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    step_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    event: Mapped[str] = mapped_column(String(40))
    actor_kind: Mapped[str] = mapped_column(String(10))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --------------------------------------------------------------------------- envelope


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceRef(_Strict):
    ref: str = Field(min_length=1, max_length=80, description="Local handle used by claims")
    kind: str = Field(min_length=1, max_length=60)
    record_id: str = Field(min_length=1, max_length=80)
    version: str | None = Field(default=None, max_length=40)
    retrieved_at: datetime | None = None


class VerifiedClaim(_Strict):
    text: str = Field(min_length=1, max_length=500)
    source_ref: str = Field(min_length=1, max_length=80)


class InferredClaim(_Strict):
    text: str = Field(min_length=1, max_length=500)
    basis: str = Field(min_length=1, max_length=500)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class TransparencyEnvelope(_Strict):
    """Seven-part contract every AI proposal must satisfy.

    A "verified" claim must cite a listed source; anything without a source can only be
    expressed as an inference. "outcome" is filled in by the server after execution.
    """

    understood: str = Field(min_length=1, max_length=1000)
    sources: list[SourceRef] = Field(default_factory=list, max_length=50)
    verified: list[VerifiedClaim] = Field(default_factory=list, max_length=50)
    inferred: list[InferredClaim] = Field(default_factory=list, max_length=50)
    recommendation: str = Field(min_length=1, max_length=1000)
    needs_human: list[str] = Field(default_factory=list, max_length=20)
    outcome: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _claims_cite_sources(self) -> TransparencyEnvelope:
        known = {s.ref for s in self.sources}
        if len(known) != len(self.sources):
            raise ValueError("source refs must be unique")
        for c in self.verified:
            if c.source_ref not in known:
                raise ValueError(f"verified claim cites unknown source '{c.source_ref}'")
        return self
