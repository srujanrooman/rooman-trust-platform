"""UEBA (User and Entity Behavior Analytics) anomaly detection tables.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    # --- User behavior baselines ---
    op.create_table(
        "ueba_baseline",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("metric_name", sa.String(100), nullable=False),
        sa.Column("metric_value_mean", sa.Float(), nullable=False, server_default="0"),
        sa.Column("metric_value_stddev", sa.Float(), nullable=False, server_default="0"),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_observed", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_observed", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ueba_baseline_tenant"),
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"], name="fk_ueba_baseline_user"),
        sa.UniqueConstraint(
            "tenant_id", "user_id", "metric_name", name="uq_ueba_baseline_tenant_user_metric"
        ),
    )
    op.create_index("ix_ueba_baseline_tenant_id", "ueba_baseline", ["tenant_id"])
    op.create_index("ix_ueba_baseline_user_id", "ueba_baseline", ["user_id"])
    op.create_index("ix_ueba_baseline_metric", "ueba_baseline", ["metric_name"])

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ueba_baseline TO trust_app")

    # --- Anomaly detections ---
    op.create_table(
        "ueba_anomaly",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("anomaly_type", sa.String(80), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False, server_default="medium"),
        sa.Column("score", sa.Float(), nullable=False, server_default="0"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "evidence_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resolution_note", sa.String(500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ueba_anomaly_tenant"),
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"], name="fk_ueba_anomaly_user"),
        sa.ForeignKeyConstraint(
            ["resolved_by"], ["app_user.id"], name="fk_ueba_anomaly_resolved_by"
        ),
    )
    op.create_index("ix_ueba_anomaly_tenant_id", "ueba_anomaly", ["tenant_id"])
    op.create_index("ix_ueba_anomaly_user_id", "ueba_anomaly", ["user_id"])
    op.create_index("ix_ueba_anomaly_anomaly_type", "ueba_anomaly", ["anomaly_type"])
    op.create_index("ix_ueba_anomaly_severity", "ueba_anomaly", ["severity"])
    op.create_index("ix_ueba_anomaly_detected_at", "ueba_anomaly", ["detected_at"])

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ueba_anomaly TO trust_app")


def downgrade() -> None:
    op.drop_index("ix_ueba_anomaly_detected_at", table_name="ueba_anomaly")
    op.drop_index("ix_ueba_anomaly_severity", table_name="ueba_anomaly")
    op.drop_index("ix_ueba_anomaly_anomaly_type", table_name="ueba_anomaly")
    op.drop_index("ix_ueba_anomaly_user_id", table_name="ueba_anomaly")
    op.drop_index("ix_ueba_anomaly_tenant_id", table_name="ueba_anomaly")
    op.drop_table("ueba_anomaly")

    op.drop_index("ix_ueba_baseline_metric", table_name="ueba_baseline")
    op.drop_index("ix_ueba_baseline_user_id", table_name="ueba_baseline")
    op.drop_index("ix_ueba_baseline_tenant_id", table_name="ueba_baseline")
    op.drop_table("ueba_baseline")
