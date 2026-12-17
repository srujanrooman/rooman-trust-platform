"""ORM models for privacy incidents and DPIAs (migration 0038)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.shared.db import Base


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


class PrivacyIncident(Base):
    __tablename__ = "privacy_incident"

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(30), server_default="reported")
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notification_deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    affected_subjects_estimate: Mapped[int | None] = mapped_column(Integer)
    data_categories: Mapped[Any] = mapped_column(JSONB, server_default=text("'[]'"))
    processing_record_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decision_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decision_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(String(1000))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notification_ref: Mapped[str | None] = mapped_column(String(300))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reported_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PrivacyDpia(Base):
    __tablename__ = "privacy_dpia"

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    processing_record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), server_default="draft")
    origin: Mapped[str] = mapped_column(String(10))
    screening: Mapped[Any] = mapped_column(JSONB, server_default=text("'{}'"))
    risks: Mapped[Any] = mapped_column(JSONB, server_default=text("'[]'"))
    residual_risk: Mapped[str | None] = mapped_column(String(10))
    conclusion: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
