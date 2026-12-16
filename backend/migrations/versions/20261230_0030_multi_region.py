"""Multi-region and data residency tables.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    # --- Region definition table (shared catalog of available regions) ---
    op.create_table(
        "region",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("region_code", sa.String(32), nullable=False, unique=True),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("endpoint_url", sa.String(500), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
    )
    op.create_index("ix_region_region_code", "region", ["region_code"])
    op.create_index("ix_region_is_enabled", "region", ["is_enabled"])

    op.execute("GRANT SELECT ON region TO trust_app")

    # --- Tenant region assignment ---
    op.add_column(
        "tenant",
        sa.Column("region_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_tenant_region",
        "tenant",
        "region",
        ["region_id"],
        ["id"],
    )
    op.create_index("ix_tenant_region_id", "tenant", ["region_id"])

    op.execute("GRANT SELECT ON tenant TO trust_app")


def downgrade() -> None:
    op.drop_constraint("fk_tenant_region", "tenant", type_="foreignkey")
    op.drop_index("ix_tenant_region_id", table_name="tenant")
    op.drop_column("tenant", "region_id")

    op.drop_index("ix_region_is_enabled", table_name="region")
    op.drop_index("ix_region_region_code", table_name="region")
    op.drop_table("region")
