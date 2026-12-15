"""Workflow task management tables.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "workflow_task",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="pending"),
        sa.Column("assignee_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("assigner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_workflow_task_tenant"),
        sa.ForeignKeyConstraint(["assignee_id"], ["app_user.id"], name="fk_workflow_task_assignee"),
        sa.ForeignKeyConstraint(["assigner_id"], ["app_user.id"], name="fk_workflow_task_assigner"),
        sa.ForeignKeyConstraint(
            ["completed_by"], ["app_user.id"], name="fk_workflow_task_completed_by"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name="fk_workflow_task_created_by"
        ),
    )

    op.create_index("ix_workflow_task_tenant_id", "workflow_task", ["tenant_id"])
    op.create_index("ix_workflow_task_assignee_id", "workflow_task", ["assignee_id"])
    op.create_index("ix_workflow_task_due_at", "workflow_task", ["due_at"])
    op.create_index("ix_workflow_task_status", "workflow_task", ["status"])

    op.execute("ALTER TABLE workflow_task ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE workflow_task FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY workflow_task_select ON workflow_task FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY workflow_task_write ON workflow_task FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON workflow_task TO trust_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS workflow_task_write ON workflow_task")
    op.execute("DROP POLICY IF EXISTS workflow_task_select ON workflow_task")
    op.execute("ALTER TABLE workflow_task DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_workflow_task_status", table_name="workflow_task")
    op.drop_index("ix_workflow_task_due_at", table_name="workflow_task")
    op.drop_index("ix_workflow_task_assignee_id", table_name="workflow_task")
    op.drop_index("ix_workflow_task_tenant_id", table_name="workflow_task")
    op.drop_table("workflow_task")
