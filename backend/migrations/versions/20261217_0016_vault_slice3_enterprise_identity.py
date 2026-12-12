"""Vault Slice 3: SCIM 2.0, directory synchronization, and Vault groups & access policies.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def _enable_tenant_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {table_name}
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table_name} TO trust_app")


def upgrade() -> None:
    op.create_table(
        "scim_token",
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
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("token_prefix", sa.String(16), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.String(80)), nullable=False),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("token_hash", name="uq_scim_token_hash"),
    )
    op.create_index("ix_scim_token_tenant", "scim_token", ["tenant_id"])
    _enable_tenant_rls("scim_token")
    op.execute(
        """
        CREATE POLICY scim_token_hash_lookup ON scim_token
        FOR SELECT
        USING (token_hash = NULLIF(current_setting('app.scim_token_hash', true), ''))
        """
    )

    op.create_table(
        "scim_user_mapping",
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
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("user_name", sa.String(320), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "meta_json",
            postgresql.JSONB(astext_type=sa.Text()),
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
        sa.UniqueConstraint("tenant_id", "external_id", name="uq_scim_user_external"),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_scim_user_tenant"),
    )
    op.create_index("ix_scim_user_mapping_tenant", "scim_user_mapping", ["tenant_id"])
    _enable_tenant_rls("scim_user_mapping")

    op.create_table(
        "vault_group",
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
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("external_id", sa.String(255), nullable=True),
        sa.Column("source", sa.String(30), nullable=False, server_default="local"),
        sa.Column(
            "role_keys",
            postgresql.ARRAY(sa.String(80)),
            nullable=False,
            server_default=sa.text("'{}'::varchar[]"),
        ),
        sa.Column(
            "policy_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.UniqueConstraint("tenant_id", "name", name="uq_vault_group_name"),
    )
    op.create_index("ix_vault_group_tenant", "vault_group", ["tenant_id"])
    _enable_tenant_rls("vault_group")

    op.create_table(
        "vault_group_member",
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
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_group.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "membership_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("membership.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("added_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("group_id", "membership_id", name="uq_vault_group_member"),
    )
    op.create_index("ix_vault_group_member_tenant", "vault_group_member", ["tenant_id"])
    op.create_index("ix_vault_group_member_membership", "vault_group_member", ["membership_id"])
    _enable_tenant_rls("vault_group_member")

    op.create_table(
        "vault_group_item_share",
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
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_group.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_item.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("access_level", sa.String(30), nullable=False, server_default="read_meta"),
        sa.Column("granted_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("group_id", "item_id", name="uq_vault_group_item_share"),
    )
    op.create_index(
        "ix_vault_group_item_share_tenant", "vault_group_item_share", ["tenant_id"]
    )
    _enable_tenant_rls("vault_group_item_share")

    op.create_table(
        "directory_connection",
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
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("provider_type", sa.String(40), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False, server_default="636"),
        sa.Column("use_tls", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "verify_tls_cert", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("ca_cert_pem", sa.Text(), nullable=True),
        sa.Column("bind_dn", sa.String(320), nullable=False),
        sa.Column("base_dn", sa.String(320), nullable=False),
        sa.Column(
            "user_filter",
            sa.String(255),
            nullable=False,
            server_default="(objectClass=person)",
        ),
        sa.Column(
            "group_filter",
            sa.String(255),
            nullable=False,
            server_default="(objectClass=groupOfNames)",
        ),
        sa.Column(
            "group_role_mapping",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "conflict_resolution",
            sa.String(30),
            nullable=False,
            server_default="directory_wins",
        ),
        sa.Column("sync_interval_minutes", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_status", sa.String(30), nullable=True),
        sa.Column("enc_version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("wrapped_dek", sa.LargeBinary(), nullable=False),
        sa.Column("key_ref", sa.String(120), nullable=False),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id"),
            nullable=False,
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
        sa.UniqueConstraint("tenant_id", "name", name="uq_directory_connection_name"),
    )
    op.create_index("ix_directory_connection_tenant", "directory_connection", ["tenant_id"])
    _enable_tenant_rls("directory_connection")

    op.create_table(
        "directory_sync_run",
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
        sa.Column(
            "connection_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("directory_connection.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("trigger_mode", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("status", sa.String(30), nullable=False, server_default="running"),
        sa.Column("users_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("users_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("users_suspended", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("groups_synced", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conflicts_resolved", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.String(500), nullable=True),
        sa.Column(
            "details_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_directory_sync_run_tenant", "directory_sync_run", ["tenant_id"])
    op.create_index(
        "ix_directory_sync_run_conn", "directory_sync_run", ["connection_id", "started_at"]
    )
    _enable_tenant_rls("directory_sync_run")


def downgrade() -> None:
    for tbl in (
        "directory_sync_run",
        "directory_connection",
        "vault_group_item_share",
        "vault_group_member",
        "vault_group",
        "scim_user_mapping",
        "scim_token",
    ):
        op.drop_table(tbl)
