"""vault: envelope-encrypted items, time-boxed grants, append-only access log, granular permissions

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = (
    "vault_item",
    "vault_grant",
    "vault_access_log",
)

VAULT_ITEM_KINDS = "('credential','api_key','certificate','secret_note')"
VAULT_ITEM_STATUSES = "('active','archived')"
VAULT_GRANT_LEVELS = "('reveal')"
VAULT_GRANT_STATUSES = "('requested','active','denied','revoked','expired')"
VAULT_ACCESS_ACTIONS = (
    "('created','rotated','reveal','grant_requested','grant_approved',"
    "'grant_denied','direct_granted','grant_revoked','grant_expired','archived')"
)

NEW_PERMISSIONS = (
    ("vault.item.update", "Update vault item metadata"),
    ("vault.item.rotate", "Rotate vault item secrets"),
    ("vault.item.archive", "Archive vault items"),
    ("vault.item.request_access", "Request time-boxed vault reveal access"),
)

ROLE_PERM_ADDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "tenant_admin",
        (
            "vault.item.update",
            "vault.item.rotate",
            "vault.item.archive",
            "vault.item.request_access",
        ),
    ),
    ("compliance_officer", ("vault.item.read_meta", "vault.item.request_access")),
    ("procurement_manager", ("vault.item.request_access",)),
    ("contract_approver", ("vault.item.request_access",)),
    ("employee", ("vault.item.request_access",)),
    ("vault_revealer", ("vault.item.read_meta", "vault.item.request_access", "vault.item.reveal")),
)


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False)


def _ts(name: str, **kw):  # type: ignore[no-untyped-def]
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.create_table(
        "vault_item",
        _pk(),
        _tenant(),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(1000)),
        sa.Column("tags", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("enc_version", sa.SmallInteger, nullable=False, server_default="1"),
        sa.Column("nonce", sa.LargeBinary, nullable=False),
        sa.Column("ciphertext", sa.LargeBinary, nullable=False),
        sa.Column("wrapped_dek", sa.LargeBinary, nullable=False),
        sa.Column("key_ref", sa.String(120), nullable=False),
        sa.Column("rotation_due_on", sa.Date),
        _ts("last_rotated_at", nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("updated_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("id", "tenant_id", name="uq_vault_item_id_tenant"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_vault_item_tenant_name"),
        sa.CheckConstraint(f"kind in {VAULT_ITEM_KINDS}", name="ck_vault_item_kind"),
        sa.CheckConstraint(f"status in {VAULT_ITEM_STATUSES}", name="ck_vault_item_status"),
        sa.CheckConstraint("length(btrim(name)) > 0", name="ck_vault_item_name_nonempty"),
        sa.CheckConstraint("enc_version = 1", name="ck_vault_item_enc_version"),
        sa.CheckConstraint("octet_length(nonce) = 12", name="ck_vault_item_nonce_len"),
        sa.CheckConstraint("octet_length(ciphertext) >= 16", name="ck_vault_item_ciphertext_len"),
        sa.CheckConstraint("octet_length(wrapped_dek) >= 16", name="ck_vault_item_wrapped_dek_len"),
        sa.CheckConstraint("length(btrim(key_ref)) > 0", name="ck_vault_item_key_ref_nonempty"),
    )
    op.create_index(
        "ix_vault_item_tenant_status_kind", "vault_item", ["tenant_id", "status", "kind"]
    )
    op.create_index("ix_vault_item_tenant_rotation", "vault_item", ["tenant_id", "rotation_due_on"])

    op.create_table(
        "vault_grant",
        _pk(),
        _tenant(),
        sa.Column("item_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("principal_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("grant_level", sa.String(20), nullable=False, server_default="reveal"),
        sa.Column("status", sa.String(20), nullable=False, server_default="requested"),
        sa.Column("justification", sa.String(500), nullable=False),
        sa.Column("decision_reason", sa.String(500)),
        sa.Column("requested_by", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("decided_by", pg.UUID(as_uuid=True)),
        _ts("decided_at"),
        _ts("expires_at", nullable=False),
        sa.Column("revoked_by", pg.UUID(as_uuid=True)),
        _ts("revoked_at"),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["item_id", "tenant_id"],
            ["vault_item.id", "vault_item.tenant_id"],
            name="fk_vault_grant_item_tenant",
        ),
        sa.CheckConstraint(f"grant_level in {VAULT_GRANT_LEVELS}", name="ck_vault_grant_level"),
        sa.CheckConstraint(f"status in {VAULT_GRANT_STATUSES}", name="ck_vault_grant_status"),
        sa.CheckConstraint(
            "length(btrim(justification)) > 0", name="ck_vault_grant_justification_nonempty"
        ),
    )
    op.create_index(
        "ix_vault_grant_tenant_item_principal_status",
        "vault_grant",
        ["tenant_id", "item_id", "principal_id", "status"],
    )
    op.create_index("ix_vault_grant_tenant_expires", "vault_grant", ["tenant_id", "expires_at"])

    op.create_table(
        "vault_access_log",
        _pk(),
        _tenant(),
        sa.Column("item_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("justification", sa.String(500)),
        _ts("occurred_at", nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["item_id", "tenant_id"],
            ["vault_item.id", "vault_item.tenant_id"],
            name="fk_vault_access_log_item_tenant",
        ),
        sa.CheckConstraint(f"action in {VAULT_ACCESS_ACTIONS}", name="ck_vault_access_log_action"),
    )
    op.create_index(
        "ix_vault_access_log_tenant_item_occurred",
        "vault_access_log",
        ["tenant_id", "item_id", "occurred_at"],
    )

    op.execute(
        """
        CREATE FUNCTION prevent_vault_access_log_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'vault_access_log is append-only';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER trg_vault_access_log_immutable
            BEFORE UPDATE OR DELETE ON vault_access_log
            FOR EACH ROW EXECUTE FUNCTION prevent_vault_access_log_mutation();
        """
    )

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )

    for perm_key, perm_desc in NEW_PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO permission (key, description) VALUES (:k, :d) ON CONFLICT DO NOTHING"
            ).bindparams(k=perm_key, d=perm_desc)
        )

    op.execute(
        sa.text(
            "INSERT INTO role (tenant_id, key, name) "
            "SELECT NULL, 'vault_revealer', 'Vault Secret Revealer' "
            "WHERE NOT EXISTS ("
            "  SELECT 1 FROM role WHERE tenant_id IS NULL AND key = 'vault_revealer'"
            ")"
        )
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

    g = f"GRANT %s ON %s TO {APP_ROLE}"
    for privs, table in (
        ("SELECT, INSERT, UPDATE", "vault_item"),
        ("SELECT, INSERT, UPDATE", "vault_grant"),
        ("SELECT, INSERT", "vault_access_log"),
    ):
        op.execute(g % (privs, table))


def downgrade() -> None:
    op.execute(
        "DELETE FROM role_permission WHERE role_id IN "
        "(SELECT id FROM role WHERE key = 'vault_revealer' AND tenant_id IS NULL)"
    )
    op.execute("DELETE FROM role WHERE key = 'vault_revealer' AND tenant_id IS NULL")
    for role_key, perm_keys in ROLE_PERM_ADDS:
        if role_key == "vault_revealer":
            continue
        for perm_key in perm_keys:
            op.execute(
                sa.text(
                    "DELETE FROM role_permission WHERE permission_key = :p "
                    "AND role_id IN (SELECT id FROM role WHERE key = :r AND tenant_id IS NULL)"
                ).bindparams(r=role_key, p=perm_key)
            )
    for perm_key, _ in NEW_PERMISSIONS:
        op.execute(sa.text("DELETE FROM permission WHERE key = :k").bindparams(k=perm_key))

    op.execute("DROP TRIGGER IF EXISTS trg_vault_access_log_immutable ON vault_access_log")
    op.execute("DROP FUNCTION IF EXISTS prevent_vault_access_log_mutation()")
    for table in reversed(TABLES):
        op.drop_table(table)
