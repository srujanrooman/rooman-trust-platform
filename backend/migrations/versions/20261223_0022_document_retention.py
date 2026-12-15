"""Retention-aware document lifecycle columns.

Revision ID: 0022
Revises: 0021
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "library_document",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column("trashed_by", pg.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column("restored_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column("restored_by", pg.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column("retention_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column(
            "permanent_delete_eligible_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_library_document_deleted_at", "library_document", ["deleted_at"]
    )
    op.create_index(
        "ix_library_document_retention_expires_at",
        "library_document",
        ["retention_expires_at"],
    )
    op.create_index(
        "ix_library_document_permanent_delete_eligible_at",
        "library_document",
        ["permanent_delete_eligible_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_library_document_permanent_delete_eligible_at")
    op.drop_index("ix_library_document_retention_expires_at")
    op.drop_index("ix_library_document_deleted_at")
    op.drop_column("library_document", "permanent_delete_eligible_at")
    op.drop_column("library_document", "retention_expires_at")
    op.drop_column("library_document", "restored_by")
    op.drop_column("library_document", "restored_at")
    op.drop_column("library_document", "trashed_by")
    op.drop_column("library_document", "deleted_at")
