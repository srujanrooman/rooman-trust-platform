"""Document retention rule assignment metadata columns.

Revision ID: 0024
Revises: 0023
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "library_document",
        sa.Column("retention_rule_id", pg.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column("retention_assigned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column("retention_assigned_by", pg.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        "ix_library_document_retention_rule_id",
        "library_document",
        ["retention_rule_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_library_document_retention_rule_id", table_name="library_document")
    op.drop_column("library_document", "retention_assigned_by")
    op.drop_column("library_document", "retention_assigned_at")
    op.drop_column("library_document", "retention_rule_id")
