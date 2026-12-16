"""AI Fine-tuning and Model Training Pipeline tables (B-09).

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "ai_training_dataset",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("source_type", sa.String(40), nullable=False, server_default="curated"),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("storage_key", sa.String(300), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="ready"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ai_dataset_tenant"),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name="fk_ai_dataset_user"),
    )
    op.create_index("ix_ai_training_dataset_tenant_id", "ai_training_dataset", ["tenant_id"])

    op.create_table(
        "ai_training_job",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("dataset_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("base_model", sa.String(120), nullable=False),
        sa.Column("target_model_name", sa.String(120), nullable=False),
        sa.Column("framework", sa.String(40), nullable=False, server_default="lora"),
        sa.Column(
            "hyperparams_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column(
            "metrics_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ai_job_tenant"),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["ai_training_dataset.id"], name="fk_ai_job_dataset"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name="fk_ai_job_user"),
    )
    op.create_index("ix_ai_training_job_tenant_id", "ai_training_job", ["tenant_id"])

    op.create_table(
        "ai_model_version",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("model_name", sa.String(120), nullable=False),
        sa.Column("version", sa.String(40), nullable=False),
        sa.Column("training_job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("eval_score", sa.Float(), nullable=True),
        sa.Column(
            "eval_report_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.String(24), nullable=False, server_default="registered"),
        sa.Column("deployed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ai_model_tenant"),
        sa.ForeignKeyConstraint(
            ["training_job_id"], ["ai_training_job.id"], name="fk_ai_model_job"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name="fk_ai_model_user"),
    )
    op.create_index("ix_ai_model_version_tenant_id", "ai_model_version", ["tenant_id"])

    for tbl in ("ai_training_dataset", "ai_training_job", "ai_model_version"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO trust_app")
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tbl}_tenant_isolation ON {tbl} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )


def downgrade() -> None:
    for tbl in ("ai_model_version", "ai_training_job", "ai_training_dataset"):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
        op.drop_table(tbl)
