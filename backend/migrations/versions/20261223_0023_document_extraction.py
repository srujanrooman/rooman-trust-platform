"""Document extraction tracking columns.

Revision ID: 0023
Revises: 0022
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "library_document",
        sa.Column("extraction_status", sa.String(20), nullable=False, server_default="pending"),
    )
    op.add_column(
        "library_document",
        sa.Column("extraction_error", sa.String(1000), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column(
            "extraction_chunk_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "library_document",
        sa.Column(
            "extraction_page_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_index(
        "ix_library_document_extraction_status",
        "library_document",
        ["extraction_status"],
    )


def downgrade() -> None:
    op.drop_index("ix_library_document_extraction_status")
    op.drop_column("library_document", "extraction_page_count")
    op.drop_column("library_document", "extraction_chunk_count")
    op.drop_column("library_document", "extracted_at")
    op.drop_column("library_document", "extraction_error")
    op.drop_column("library_document", "extraction_status")
