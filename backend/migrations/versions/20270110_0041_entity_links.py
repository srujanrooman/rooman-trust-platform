"""Entity link layer: typed, tenant-isolated cross-module links.

Revision ID: 0041
Revises: 0040
Create Date: 2027-01-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_UUID = postgresql.UUID(as_uuid=True)

NEW_PERMISSIONS = [
    ("link.read", "Read links between records"),
    ("link.manage", "Create and remove links between records"),
    ("link.verify", "Verify AI-proposed links between records (human only)"),
]
_ALL = ["link.read", "link.manage", "link.verify"]
ROLE_PERM_ADDS = [
    ("tenant_admin", _ALL),
    ("compliance_officer", _ALL),
    ("procurement_manager", _ALL),
    ("contract_approver", ["link.read"]),
    ("auditor", ["link.read"]),
]


def upgrade() -> None:
    op.create_table(
        "entity_link",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("from_type", sa.String(40), nullable=False),
        sa.Column("from_id", _UUID, nullable=False),
        sa.Column("to_type", sa.String(40), nullable=False),
        sa.Column("to_id", _UUID, nullable=False),
        sa.Column("relation", sa.String(30), nullable=False),
        sa.Column("origin", sa.String(10), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("created_by", _UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("verified_by", _UUID, nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_by", _UUID, nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_entity_link_tenant"),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name="fk_entity_link_creator"),
        sa.ForeignKeyConstraint(["verified_by"], ["app_user.id"], name="fk_entity_link_verifier"),
        sa.ForeignKeyConstraint(["removed_by"], ["app_user.id"], name="fk_entity_link_remover"),
        sa.CheckConstraint("origin IN ('human','ai','system')", name="ck_entity_link_origin"),
        sa.CheckConstraint(
            "NOT (from_type = to_type AND from_id = to_id)", name="ck_entity_link_not_self"
        ),
        sa.CheckConstraint(
            "(verified_by IS NULL) = (verified_at IS NULL)", name="ck_entity_link_verified_pair"
        ),
        sa.CheckConstraint(
            "(removed_by IS NULL) = (removed_at IS NULL)", name="ck_entity_link_removed_pair"
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_entity_link_confidence",
        ),
    )
    op.create_index(
        "uq_entity_link_active",
        "entity_link",
        ["tenant_id", "from_type", "from_id", "to_type", "to_id", "relation"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index("ix_entity_link_from", "entity_link", ["tenant_id", "from_type", "from_id"])
    op.create_index("ix_entity_link_to", "entity_link", ["tenant_id", "to_type", "to_id"])
    op.execute("ALTER TABLE entity_link ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE entity_link FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY entity_link_select ON entity_link FOR SELECT USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        "CREATE POLICY entity_link_write ON entity_link FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON entity_link TO trust_app")
    for key, desc in NEW_PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO permission (key, description) VALUES (:k, :d) ON CONFLICT DO NOTHING"
            ).bindparams(k=key, d=desc)
        )
    for role_key, perm_keys in ROLE_PERM_ADDS:
        for perm_key in perm_keys:
            op.execute(
                sa.text(
                    "INSERT INTO role_permission (role_id, permission_key) "
                    "SELECT id, :p FROM role WHERE key = :r AND tenant_id IS NULL "
                    "ON CONFLICT DO NOTHING"
                ).bindparams(r=role_key, p=perm_key)
            )


def downgrade() -> None:
    for key, _ in NEW_PERMISSIONS:
        op.execute(
            sa.text("DELETE FROM role_permission WHERE permission_key = :k").bindparams(k=key)
        )
        op.execute(sa.text("DELETE FROM permission WHERE key = :k").bindparams(k=key))
    op.execute("DROP POLICY IF EXISTS entity_link_write ON entity_link")
    op.execute("DROP POLICY IF EXISTS entity_link_select ON entity_link")
    op.drop_table("entity_link")
