"""Document check-in/check-out and version notes.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "library_document",
        sa.Column("checked_out_by", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "library_document",
        sa.Column("checked_out_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_library_document_checked_out_by",
        "library_document",
        "app_user",
        ["checked_out_by"],
        ["id"],
    )
    op.add_column(
        "library_version",
        sa.Column("version_note", sa.String(500), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("library_version", "version_note")
    op.drop_constraint("fk_library_document_checked_out_by", "library_document", type_="foreignkey")
    op.drop_column("library_document", "checked_out_at")
    op.drop_column("library_document", "checked_out_by")
