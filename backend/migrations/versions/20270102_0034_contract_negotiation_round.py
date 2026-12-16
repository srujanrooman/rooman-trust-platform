"""Contract negotiation rounds: groups redlines and comments exchanged with a counterparty.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-21 14:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def _pk() -> sa.Column:
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _tenant() -> sa.Column:
    return sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False)


def _ts(name: str, **kw):
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    # 1. Create the contract_negotiation_round table
    op.create_table(
        "contract_negotiation_round",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("round_no", sa.Integer, nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default=sa.text("'open'"),
        ),
        sa.Column("initiated_by", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "initiated_by_label",
            sa.String(200),
            nullable=True,
        ),
        sa.Column(
            "summary",
            sa.String(2000),
            nullable=True,
        ),
        sa.Column(
            "closed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "closed_by",
            pg.UUID(as_uuid=True),
            nullable=True,
        ),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("updated_at", nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["contract_id", "tenant_id"],
            ["contract.id", "contract.tenant_id"],
            name="fk_contract_negotiation_round_contract_tenant",
        ),
        sa.CheckConstraint(
            "status in ('open','closed')",
            name="ck_contract_negotiation_round_status",
        ),
    )
    op.create_index(
        "ix_contract_negotiation_round_contract",
        "contract_negotiation_round",
        ["tenant_id", "contract_id"],
    )

    # 2. Grant privileges to trust_app
    op.execute(
        sa.text("GRANT SELECT, INSERT, UPDATE, DELETE ON contract_negotiation_round TO trust_app")
    )

    # 3. Enable RLS and tenant isolation policy
    op.execute("ALTER TABLE contract_negotiation_round ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE contract_negotiation_round FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON contract_negotiation_round TO {APP_ROLE} "
        f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
    )


def downgrade() -> None:
    # 1. Drop the tenant isolation policy
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON contract_negotiation_round")

    # 2. Disable RLS and revoke privileges
    op.execute("ALTER TABLE contract_negotiation_round DISABLE ROW LEVEL SECURITY")
    op.execute(
        sa.text(
            "REVOKE SELECT, INSERT, UPDATE, DELETE ON contract_negotiation_round FROM trust_app"
        )
    )

    # 3. Drop the table
    op.drop_table("contract_negotiation_round")
