"""UEBA (User and Entity Behavior Analytics) models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.shared.db import Base

_TRUE = text("true")
_FALSE = text("false")


class UebaBaseline(Base):
    """User behavior baseline - statistical profile of normal behavior per user/metric."""

    __tablename__ = "ueba_baseline"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ueba_baseline_tenant"),
        ForeignKeyConstraint(["user_id"], ["app_user.id"], name="fk_ueba_baseline_user"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(100), nullable=False)
    metric_value_mean: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    metric_value_stddev: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    first_observed: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_observed: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "tenant_id": str(self.tenant_id),
            "user_id": str(self.user_id),
            "metric_name": self.metric_name,
            "metric_value_mean": self.metric_value_mean,
            "metric_value_stddev": self.metric_value_stddev,
            "sample_count": self.sample_count,
            "first_observed": self.first_observed.isoformat()
            if self.first_observed
            else None,
            "last_observed": self.last_observed.isoformat()
            if self.last_observed
            else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class UebaAnomaly(Base):
    """Detected anomaly - unusual user behavior compared to baseline."""

    __tablename__ = "ueba_anomaly"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ueba_anomaly_tenant"),
        ForeignKeyConstraint(["user_id"], ["app_user.id"], name="fk_ueba_anomaly_user"),
        ForeignKeyConstraint(
            ["resolved_by"], ["app_user.id"], name="fk_ueba_anomaly_resolved_by"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    anomaly_type: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, server_default="medium")
    score: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    resolution_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "tenant_id": str(self.tenant_id),
            "user_id": str(self.user_id),
            "anomaly_type": self.anomaly_type,
            "severity": self.severity,
            "score": self.score,
            "confidence": self.confidence,
            "description": self.description,
            "evidence": self.evidence_json or {},
            "detected_at": self.detected_at.isoformat() if self.detected_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
            "resolved_by": str(self.resolved_by) if self.resolved_by else None,
            "resolution_note": self.resolution_note,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
