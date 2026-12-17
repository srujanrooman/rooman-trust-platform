"""SAML 2.0 Enterprise Identity tables.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "saml_idp_config",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_id", sa.String(500), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("sso_url", sa.String(1000), nullable=False),
        sa.Column("slo_url", sa.String(1000), nullable=True),
        sa.Column("x509_cert", sa.Text(), nullable=False),
        sa.Column(
            "attribute_map_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("auto_provision", sa.Boolean(), nullable=False, server_default=sa.text("false")),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_saml_idp_tenant"),
        sa.UniqueConstraint("tenant_id", "entity_id", name="uq_saml_idp_tenant_entity"),
    )
    op.create_index("ix_saml_idp_tenant_id", "saml_idp_config", ["tenant_id"])
    op.create_index("ix_saml_idp_entity_id", "saml_idp_config", ["entity_id"])
    op.create_index("ix_saml_idp_is_active", "saml_idp_config", ["is_active"])

    op.execute("ALTER TABLE saml_idp_config ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE saml_idp_config FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY saml_idp_select ON saml_idp_config FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY saml_idp_write ON saml_idp_config FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON saml_idp_config TO trust_app")

    op.create_table(
        "saml_identity",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idp_entity_id", sa.String(500), nullable=False),
        sa.Column("saml_subject", sa.String(500), nullable=False),
        sa.Column("name_id", sa.String(500), nullable=True),
        sa.Column("name_id_format", sa.String(200), nullable=True),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("first_name", sa.String(200), nullable=True),
        sa.Column("last_name", sa.String(200), nullable=True),
        sa.Column(
            "groups_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "last_login_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_saml_identity_tenant"),
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"], name="fk_saml_identity_user"),
        sa.UniqueConstraint("idp_entity_id", "saml_subject", name="uq_saml_identity_subject"),
    )
    op.create_index("ix_saml_identity_tenant_id", "saml_identity", ["tenant_id"])
    op.create_index("ix_saml_identity_user_id", "saml_identity", ["user_id"])
    op.create_index("ix_saml_identity_idp_entity_id", "saml_identity", ["idp_entity_id"])
    op.create_index("ix_saml_identity_email", "saml_identity", ["email"])

    op.execute("ALTER TABLE saml_identity ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE saml_identity FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY saml_identity_select ON saml_identity FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY saml_identity_write ON saml_identity FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON saml_identity TO trust_app")

    op.create_table(
        "saml_authn_request",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idp_entity_id", sa.String(500), nullable=False),
        sa.Column("request_id", sa.String(100), nullable=False),
        sa.Column("destination", sa.String(1000), nullable=False),
        sa.Column("relay_state", sa.String(500), nullable=True),
        sa.Column("issue_instant", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_saml_authn_tenant"),
        sa.UniqueConstraint("request_id", name="uq_saml_authn_request_id"),
    )
    op.create_index("ix_saml_authn_tenant_id", "saml_authn_request", ["tenant_id"])
    op.create_index("ix_saml_authn_request_id", "saml_authn_request", ["request_id"])
    op.create_index("ix_saml_authn_expires_at", "saml_authn_request", ["expires_at"])

    op.execute("ALTER TABLE saml_authn_request ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE saml_authn_request FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY saml_authn_select ON saml_authn_request FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY saml_authn_write ON saml_authn_request FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON saml_authn_request TO trust_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS saml_authn_write ON saml_authn_request")
    op.execute("DROP POLICY IF EXISTS saml_authn_select ON saml_authn_request")
    op.execute("ALTER TABLE saml_authn_request DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_saml_authn_expires_at", table_name="saml_authn_request")
    op.drop_index("ix_saml_authn_request_id", table_name="saml_authn_request")
    op.drop_index("ix_saml_authn_tenant_id", table_name="saml_authn_request")
    op.drop_table("saml_authn_request")

    op.execute("DROP POLICY IF EXISTS saml_identity_write ON saml_identity")
    op.execute("DROP POLICY IF EXISTS saml_identity_select ON saml_identity")
    op.execute("ALTER TABLE saml_identity DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_saml_identity_email", table_name="saml_identity")
    op.drop_index("ix_saml_identity_idp_entity_id", table_name="saml_identity")
    op.drop_index("ix_saml_identity_user_id", table_name="saml_identity")
    op.drop_index("ix_saml_identity_tenant_id", table_name="saml_identity")
    op.drop_table("saml_identity")

    op.execute("DROP POLICY IF EXISTS saml_idp_write ON saml_idp_config")
    op.execute("DROP POLICY IF EXISTS saml_idp_select ON saml_idp_config")
    op.execute("ALTER TABLE saml_idp_config DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_saml_idp_is_active", table_name="saml_idp_config")
    op.drop_index("ix_saml_idp_entity_id", table_name="saml_idp_config")
    op.drop_index("ix_saml_idp_tenant_id", table_name="saml_idp_config")
    op.drop_table("saml_idp_config")
