"""identity, membership, invitation, roles/permissions, platform audit + RLS

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from trust.platform.authorization.catalogue import PERMISSIONS, ROLES

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
USER_CTX = "NULLIF(current_setting('app.user_id', true), '')::uuid"


def _uuid_pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _ts(name: str, **kw):  # type: ignore[no-untyped-def]
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.create_table(
        "app_user",
        _uuid_pk(),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.String(255)),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("email_verified", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("failed_login_count", sa.Integer, nullable=False, server_default="0"),
        _ts("locked_until"),
        sa.Column("is_platform_admin", sa.Boolean, nullable=False, server_default=sa.text("false")),
        _ts("created_at", server_default=sa.func.now()),
        _ts("updated_at", server_default=sa.func.now()),
        sa.UniqueConstraint("email", name="uq_app_user_email"),
        sa.CheckConstraint("status in ('active','disabled')", name="ck_app_user_status"),
        sa.CheckConstraint("email = lower(email)", name="ck_app_user_email_lower"),
    )
    op.create_table(
        "external_identity",
        _uuid_pk(),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("issuer", sa.String(300), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        sa.UniqueConstraint("issuer", "subject", name="uq_external_identity_subject"),
    )
    op.create_table(
        "auth_session",
        _uuid_pk(),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False),
        sa.Column("refresh_hash", sa.String(64), nullable=False),
        sa.Column("previous_refresh_hash", sa.String(64)),
        sa.Column("auth_method", sa.String(20), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        _ts("last_used_at", server_default=sa.func.now()),
        _ts("idle_expires_at", nullable=False),
        _ts("absolute_expires_at", nullable=False),
        _ts("revoked_at"),
        sa.Column("revoked_reason", sa.String(60)),
    )
    op.create_index("ix_auth_session_user", "auth_session", ["user_id"])
    for name in ("password_reset_token", "email_verification_token"):
        op.create_table(
            name,
            _uuid_pk(),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column(
                "user_id", pg.UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False
            ),
            _ts("expires_at", nullable=False),
            _ts("used_at"),
            _ts("created_at", server_default=sa.func.now()),
            sa.UniqueConstraint("token_hash", name=f"uq_{name}_token_hash"),
        )
    op.create_table(
        "platform_audit_event",
        _uuid_pk(),
        _ts("occurred_at", server_default=sa.func.now()),
        sa.Column("actor_id", pg.UUID(as_uuid=True)),
        sa.Column("action", sa.String(120), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("correlation_id", sa.String(128), nullable=False),
        sa.Column("metadata", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    )

    # --- Authorization catalogue (seeded BEFORE any RLS is enabled) ---
    op.create_table(
        "permission",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("description", sa.String(200), nullable=False),
    )
    op.create_table(
        "role",
        _uuid_pk(),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id")),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.UniqueConstraint("tenant_id", "key", name="uq_role_tenant_key"),
    )
    op.create_table(
        "role_permission",
        sa.Column("role_id", pg.UUID(as_uuid=True), sa.ForeignKey("role.id"), nullable=False),
        sa.Column("permission_key", sa.String(80), sa.ForeignKey("permission.key"), nullable=False),
        sa.PrimaryKeyConstraint("role_id", "permission_key", name="pk_role_permission"),
    )

    op.create_table(
        "membership",
        _uuid_pk(),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("user_kind", sa.String(20), nullable=False, server_default="internal"),
        sa.Column("vendor_id", pg.UUID(as_uuid=True)),
        _ts("created_at", server_default=sa.func.now()),
        _ts("updated_at", server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_membership_tenant_user"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_membership_id_tenant"),
        sa.CheckConstraint(
            "status in ('active','suspended','removed')", name="ck_membership_status"
        ),
        sa.CheckConstraint("user_kind in ('internal','external')", name="ck_membership_kind"),
    )
    op.create_table(
        "membership_role",
        sa.Column("membership_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("role_id", pg.UUID(as_uuid=True), sa.ForeignKey("role.id"), nullable=False),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False),
        sa.PrimaryKeyConstraint("membership_id", "role_id", name="pk_membership_role"),
        # Composite FK: a role grant can only point at a membership of the SAME tenant.
        sa.ForeignKeyConstraint(
            ["membership_id", "tenant_id"],
            ["membership.id", "membership.tenant_id"],
            name="fk_membership_role_membership",
        ),
    )
    op.create_table(
        "invitation",
        _uuid_pk(),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("role_keys", pg.ARRAY(sa.String(80)), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("invited_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("expires_at", nullable=False),
        _ts("used_at"),
        _ts("revoked_at"),
        _ts("created_at", server_default=sa.func.now()),
        sa.UniqueConstraint("token_hash", name="uq_invitation_token_hash"),
    )

    # Seed catalogue while the migration owner has unrestricted access.
    perm_t = sa.table("permission", sa.column("key"), sa.column("description"))
    op.bulk_insert(perm_t, [{"key": k, "description": d} for k, d in PERMISSIONS.items()])
    conn = op.get_bind()
    for key, (name, perms) in ROLES.items():
        role_id = conn.execute(
            sa.text("INSERT INTO role (key, name) VALUES (:k, :n) RETURNING id"),
            {"k": key, "n": name},
        ).scalar_one()
        for p in perms:
            conn.execute(
                sa.text("INSERT INTO role_permission (role_id, permission_key) VALUES (:r, :p)"),
                {"r": role_id, "p": p},
            )

    # --- RLS on tenant-owned tables ---
    for table in ("membership", "membership_role", "invitation"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )
    # A user may see ONLY their own memberships across tenants (to choose/validate a tenant at
    # login). SELECT only: no write path exists through this policy.
    op.execute(f"CREATE POLICY self_select ON membership FOR SELECT USING (user_id = {USER_CTX})")
    # Tenant roles (tenant_id NOT NULL) are tenant-scoped; system roles (NULL) are visible to all.
    op.execute("ALTER TABLE role ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE role FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY role_visibility ON role FOR SELECT "
        f"USING (tenant_id IS NULL OR tenant_id = {TENANT_CTX})"
    )

    # --- Grants (least privilege; runtime role is not the owner) ---
    g = f"GRANT %s ON %s TO {APP_ROLE}"
    for stmt in (
        ("SELECT, INSERT, UPDATE", "app_user"),
        ("SELECT, INSERT", "external_identity"),
        ("SELECT, INSERT, UPDATE", "auth_session"),
        ("SELECT, INSERT, UPDATE", "password_reset_token"),
        ("SELECT, INSERT, UPDATE", "email_verification_token"),
        ("SELECT, INSERT", "platform_audit_event"),
        ("SELECT", "permission"),
        ("SELECT", "role"),
        ("SELECT", "role_permission"),
        ("SELECT, INSERT, UPDATE", "membership"),
        ("SELECT, INSERT, DELETE", "membership_role"),
        ("SELECT, INSERT, UPDATE", "invitation"),
    ):
        op.execute(g % stmt)


def downgrade() -> None:
    for table in (
        "invitation",
        "membership_role",
        "membership",
        "role_permission",
        "role",
        "permission",
        "platform_audit_event",
        "email_verification_token",
        "password_reset_token",
        "auth_session",
        "external_identity",
        "app_user",
    ):
        op.drop_table(table)
