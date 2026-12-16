"""Workflow state machines and workflow-linked task columns.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "workflow",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenant.id"),
            nullable=False,
        ),
        sa.Column("contract_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("form_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("current_state", sa.String(50), nullable=False, server_default="draft"),
        sa.Column(
            "transitions_config",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("tenant_id", "contract_id", name="uq_workflow_tenant_contract"),
        sa.UniqueConstraint("tenant_id", "form_id", name="uq_workflow_tenant_form"),
    )
    op.create_index("ix_workflow_tenant_id", "workflow", ["tenant_id"])

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON workflow TO trust_app")
    op.execute("ALTER TABLE workflow ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE workflow FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON workflow "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.add_column(
        "workflow_task",
        sa.Column(
            "workflow_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.add_column("workflow_task", sa.Column("name", sa.String(200), nullable=True))
    op.add_column("workflow_task", sa.Column("required_for_state", sa.String(50), nullable=True))
    op.create_index("ix_workflow_task_workflow_id", "workflow_task", ["workflow_id"])


def downgrade() -> None:
    op.drop_index("ix_workflow_task_workflow_id", table_name="workflow_task")
    op.drop_column("workflow_task", "required_for_state")
    op.drop_column("workflow_task", "name")
    op.drop_column("workflow_task", "workflow_id")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON workflow")
    op.drop_index("ix_workflow_tenant_id", table_name="workflow")
    op.drop_table("workflow")
