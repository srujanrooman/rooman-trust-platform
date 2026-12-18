"""Disposable-database migration regression tests (never touches any existing dev/compose DB)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from trust.platform.authorization.catalogue import PERMISSIONS, ROLES
from trust.shared.settings import get_settings

pytestmark = pytest.mark.integration

BACKEND = Path(__file__).resolve().parents[2] / "backend"
DOCUMENT_0021_PERMS = {"document.read", "document.write", "document.share"}
AI_PLAN_0036_PERMS = {"ai.plan.create", "ai.plan.read", "ai.plan.decide"}
GRC_0037_PERMS = {"grc.mapping.decide"}
PRIVACY_0038_PERMS = {"privacy.incident.manage", "privacy.dpia.manage", "privacy.decision.sign"}
LINK_0041_PERMS = {"link.read", "link.manage", "link.verify"}
WORKFLOW_0042_PERMS = {"workflow.task.read"}


@contextmanager
def _disposable_postgres() -> Iterator[tuple[Engine, Config]]:
    try:
        from testcontainers.postgres import PostgresContainer

        container = PostgresContainer("postgres:17-alpine", driver="psycopg")
        container.start()
    except Exception as exc:  # noqa: BLE001 — Docker/runtime errors make this test unavailable
        if os.environ.get("CI"):
            pytest.fail(f"no Docker/PostgreSQL available for migration tests in CI: {exc}")
        pytest.skip(f"no Docker/PostgreSQL available for migration tests: {exc}")

    prev_url = os.environ.get("TRUST_MIGRATION_DATABASE_URL")
    try:
        owner_url = container.get_connection_url()
        engine = create_engine(owner_url)
        with engine.begin() as c:
            c.execute(
                text(
                    "CREATE ROLE trust_app LOGIN PASSWORD 'disposable-pw' "
                    "NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
                )
            )
            c.execute(text("GRANT USAGE ON SCHEMA public TO trust_app"))

        os.environ["TRUST_MIGRATION_DATABASE_URL"] = owner_url
        get_settings.cache_clear()
        cfg = Config(str(BACKEND / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND / "migrations"))
        try:
            yield engine, cfg
        finally:
            engine.dispose()
    finally:
        if prev_url is None:
            os.environ.pop("TRUST_MIGRATION_DATABASE_URL", None)
        else:
            os.environ["TRUST_MIGRATION_DATABASE_URL"] = prev_url
        get_settings.cache_clear()
        container.stop()


PRIVACY_0008_PERMS = frozenset(
    {
        "privacy.read",
        "privacy.hold.manage",
        "privacy.retention.manage",
        "privacy.inventory.manage",
        "privacy.evidence.manage",
    }
)


def _role_perms(engine: Engine, role_key: str) -> set[str]:
    with engine.connect() as c:
        return set(
            c.execute(
                text(
                    "SELECT rp.permission_key FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "WHERE r.key = :k AND r.tenant_id IS NULL"
                ),
                {"k": role_key},
            ).scalars()
        )


def test_0021_document_library_upgrade_downgrade_and_recovery() -> None:
    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0021")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0021"
            for table in (
                "library_folder",
                "library_document",
                "library_version",
                "library_share",
            ):
                assert (
                    c.execute(text("SELECT to_regclass(:name)"), {"name": table}).scalar_one()
                    == table
                )
                assert c.execute(
                    text(
                        "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:name)"
                    ),
                    {"name": table},
                ).scalar_one()
            indexes = set(
                c.execute(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
                ).scalars()
            )
            assert {
                "ix_library_folder_tenant_id",
                "ix_library_folder_parent_id",
                "ix_library_document_tenant_id",
                "ix_library_document_folder_id",
            } <= indexes

        command.downgrade(cfg, "0020")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0020"
            assert (
                c.execute(text("SELECT to_regclass('public.library_document')")).scalar_one()
                is None
            )
            assert not set(
                c.execute(text("SELECT key FROM permission WHERE key LIKE 'document.%'")).scalars()
            )

        command.upgrade(cfg, "head")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0042"
            assert (
                c.execute(text("SELECT to_regclass('public.library_document')")).scalar_one()
                == "library_document"
            )


def test_fresh_install_step_ownership_and_catalogue_parity() -> None:
    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0002")
        assert _role_perms(engine, "external_vendor") == {
            "vendor.document.upload",
            "form.submit",
            "workflow.task.complete",
        }

        command.upgrade(cfg, "0003")
        assert _role_perms(engine, "external_vendor") == {
            "vendor.read",
            "vendor.document.upload",
            "vendor.submit",
            "vendor.profile.update",
            "form.submit",
            "workflow.task.complete",
        }

        command.upgrade(cfg, "0004")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0004"
            perms_0004 = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert "form.review" not in perms_0004

        command.upgrade(cfg, "0005")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0005"
            perms_0005 = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert "form.review" in perms_0005
        assert "vault.item.rotate" not in perms_0005

        command.upgrade(cfg, "0006")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0006"
            perms = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert (
            perms
            == set(PERMISSIONS)
            - PRIVACY_0008_PERMS
            - DOCUMENT_0021_PERMS
            - AI_PLAN_0036_PERMS
            - GRC_0037_PERMS
            - PRIVACY_0038_PERMS
            - LINK_0041_PERMS
            - WORKFLOW_0042_PERMS
        )
        for role_key, (_, expected) in ROLES.items():
            assert (
                _role_perms(engine, role_key)
                == set(expected)
                - PRIVACY_0008_PERMS
                - DOCUMENT_0021_PERMS
                - AI_PLAN_0036_PERMS
                - GRC_0037_PERMS
                - PRIVACY_0038_PERMS
                - LINK_0041_PERMS
                - WORKFLOW_0042_PERMS
            ), role_key


def test_0004_downgrade_to_0003_and_reupgrade_preserves_0003_state() -> None:
    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "head")
        assert "contract.read" in _role_perms(engine, "external_vendor")

        command.downgrade(cfg, "0003")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0003"
            assert c.execute(text("SELECT to_regclass('public.contract')")).scalar() is None
            permission_keys = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert "contract.read" in permission_keys
        assert _role_perms(engine, "external_vendor") == {
            "vendor.read",
            "vendor.document.upload",
            "vendor.submit",
            "vendor.profile.update",
            "form.submit",
            "workflow.task.complete",
        }

        command.upgrade(cfg, "head")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0042"
            assert c.execute(text("SELECT to_regclass('public.contract')")).scalar() == "contract"
            assert c.execute(text("SELECT to_regclass('public.form')")).scalar() == "form"
            assert (
                c.execute(text("SELECT to_regclass('public.vault_item')")).scalar() == "vault_item"
            )
            assert (
                c.execute(text("SELECT to_regclass('public.privacy_request')")).scalar()
                == "privacy_request"
            )
        for role_key, (_, expected) in ROLES.items():
            assert _role_perms(engine, role_key) == set(expected), role_key


def test_0005_downgrade_to_0004_reupgrade_and_db_integrity_constraints() -> None:
    import uuid

    from sqlalchemy.exc import DBAPIError

    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "head")
        assert "form.review" in _role_perms(engine, "compliance_officer")
        assert "form.review" in _role_perms(engine, "procurement_manager")

        # Verify append-only trigger & composite FK integrity on 0005 tables.
        tid = uuid.uuid4()
        f1, f2 = uuid.uuid4(), uuid.uuid4()
        v1, v2 = uuid.uuid4(), uuid.uuid4()
        sub1 = uuid.uuid4()
        hist1 = uuid.uuid4()
        actor = uuid.uuid4()
        with engine.begin() as c:
            c.execute(
                text("INSERT INTO tenant (id, slug, name) VALUES (:i, 't-m5', 'M5')"),
                {"i": tid},
            )
            c.execute(
                text(
                    "INSERT INTO form (id, tenant_id, key, title, created_by) "
                    "VALUES (:f1, :t, 'f1', 'F1', :a), (:f2, :t, 'f2', 'F2', :a)"
                ),
                {"f1": f1, "f2": f2, "t": tid, "a": actor},
            )
            c.execute(
                text(
                    "INSERT INTO form_version (id, tenant_id, form_id, version_no, schema, created_by) "
                    "VALUES (:v1, :t, :f1, 1, '{}'::jsonb, :a), "
                    "(:v2, :t, :f2, 1, '{}'::jsonb, :a)"
                ),
                {"v1": v1, "v2": v2, "f1": f1, "f2": f2, "t": tid, "a": actor},
            )
            c.execute(
                text(
                    "INSERT INTO form_submission (id, tenant_id, form_id, form_version_id, submitter_id) "
                    "VALUES (:s, :t, :f1, :v1, :a)"
                ),
                {"s": sub1, "t": tid, "f1": f1, "v1": v1, "a": actor},
            )
            c.execute(
                text(
                    "INSERT INTO form_submission_history (id, tenant_id, submission_id, to_status, actor_id) "
                    "VALUES (:h, :t, :s, 'draft', :a)"
                ),
                {"h": hist1, "t": tid, "s": sub1, "a": actor},
            )

        # Cross-form current_version_id must be rejected at COMMIT.
        with pytest.raises(DBAPIError), engine.begin() as c:
            c.execute(
                text("UPDATE form SET current_version_id = :v2 WHERE id = :f1"),
                {"v2": v2, "f1": f1},
            )

        # form_ai_suggestion referencing sub1 (from f1/v1) under f2/v2 must be rejected.
        with pytest.raises(DBAPIError), engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO form_ai_suggestion "
                    "(tenant_id, form_id, form_version_id, submission_id, kind, confidence, method) "
                    "VALUES (:t, :f2, :v2, :s, 'missing_field', 0.8, 'rule-based-v1')"
                ),
                {"t": tid, "f2": f2, "v2": v2, "s": sub1},
            )

        # form_submission_history mutation trigger blocks UPDATE and DELETE.
        with pytest.raises(DBAPIError), engine.begin() as c:
            c.execute(text("UPDATE form_submission_history SET to_status = 'accepted'"))
        with pytest.raises(DBAPIError), engine.begin() as c:
            c.execute(text("DELETE FROM form_submission_history"))

        # Downgrade 0005 -> 0004 removes only 0005 objects and preserves 0004.
        command.downgrade(cfg, "0004")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0004"
            assert c.execute(text("SELECT to_regclass('public.form')")).scalar() is None
            assert c.execute(text("SELECT to_regclass('public.contract')")).scalar() == "contract"
            perms_0004 = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert "form.review" not in perms_0004
        assert "contract.read" in _role_perms(engine, "external_vendor")

        # Re-upgrade 0004 -> 0005 restores 0005 objects and form.review; 0006 restores full parity.
        command.upgrade(cfg, "0005")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0005"
            assert c.execute(text("SELECT to_regclass('public.form')")).scalar() == "form"
        assert "form.review" in _role_perms(engine, "compliance_officer")
        command.upgrade(cfg, "0006")
        for role_key, (_, expected) in ROLES.items():
            assert (
                _role_perms(engine, role_key)
                == set(expected)
                - PRIVACY_0008_PERMS
                - DOCUMENT_0021_PERMS
                - AI_PLAN_0036_PERMS
                - GRC_0037_PERMS
                - PRIVACY_0038_PERMS
                - LINK_0041_PERMS
                - WORKFLOW_0042_PERMS
            ), role_key


def test_trust_app_cannot_alter_or_bypass_form_submission_history() -> None:
    import uuid

    from sqlalchemy.exc import DBAPIError

    with _disposable_postgres() as (owner_engine, cfg):
        command.upgrade(cfg, "0005")
        app_url = owner_engine.url.set(
            username="trust_app", password="disposable-pw"
        ).render_as_string(hide_password=False)
        app_engine = create_engine(app_url)
        try:
            forms_tables = (
                "form",
                "form_version",
                "form_submission",
                "form_submission_history",
                "form_attachment",
                "form_ai_suggestion",
            )
            with owner_engine.connect() as c:
                role = c.execute(
                    text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'trust_app'")
                ).one()
                assert role.rolsuper is False and role.rolbypassrls is False
                owners = c.execute(
                    text("SELECT tablename, tableowner FROM pg_tables WHERE tablename = ANY(:t)"),
                    {"t": list(forms_tables)},
                ).all()
            assert len(owners) == len(forms_tables)
            assert all(row.tableowner != "trust_app" for row in owners)

            tid = uuid.uuid4()
            fid, vid, sid, actor = (
                uuid.uuid4(),
                uuid.uuid4(),
                uuid.uuid4(),
                uuid.uuid4(),
            )
            with owner_engine.begin() as c:
                c.execute(
                    text("INSERT INTO tenant (id, slug, name) VALUES (:i, 't-own', 'Own')"),
                    {"i": tid},
                )
                c.execute(
                    text(
                        "INSERT INTO form (id, tenant_id, key, title, created_by) "
                        "VALUES (:f, :t, 'f-own', 'F', :a)"
                    ),
                    {"f": fid, "t": tid, "a": actor},
                )
                c.execute(
                    text(
                        "INSERT INTO form_version (id, tenant_id, form_id, version_no, schema, created_by) "
                        "VALUES (:v, :t, :f, 1, '{}'::jsonb, :a)"
                    ),
                    {"v": vid, "t": tid, "f": fid, "a": actor},
                )
                c.execute(
                    text(
                        "INSERT INTO form_submission (id, tenant_id, form_id, form_version_id, submitter_id) "
                        "VALUES (:s, :t, :f, :v, :a)"
                    ),
                    {"s": sid, "t": tid, "f": fid, "v": vid, "a": actor},
                )
                c.execute(
                    text(
                        "INSERT INTO form_submission_history (tenant_id, submission_id, to_status, actor_id) "
                        "VALUES (:t, :s, 'draft', :a)"
                    ),
                    {"t": tid, "s": sid, "a": actor},
                )

            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid)},
                )
                c.execute(text("UPDATE form_submission_history SET to_status = 'accepted'"))

            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid)},
                )
                c.execute(text("DELETE FROM form_submission_history"))

            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text(
                        "ALTER TABLE form_submission_history "
                        "DISABLE TRIGGER trg_form_submission_history_immutable"
                    )
                )

            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(text("ALTER TABLE form_submission_history DISABLE TRIGGER ALL"))

            # Step 17: migration 0006 downgrade -> 0005 -> re-upgrade -> 0006, RLS, FKs,
            # append-only vault_access_log, and exact 10-value access action constraint.
            command.downgrade(cfg, "0005")
            command.upgrade(cfg, "0006")
            with owner_engine.connect() as c:
                assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0006"
                vault_tables = ("vault_item", "vault_grant", "vault_access_log")
                owners = c.execute(
                    text("SELECT tablename, tableowner FROM pg_tables WHERE tablename = ANY(:t)"),
                    {"t": list(vault_tables)},
                ).all()
                rls = c.execute(
                    text(
                        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                        "WHERE relname = ANY(:t)"
                    ),
                    {"t": list(vault_tables)},
                ).all()
                assert len(owners) == 3 and all(row.tableowner != "trust_app" for row in owners)
                assert len(rls) == 3 and all(
                    r.relrowsecurity and r.relforcerowsecurity for r in rls
                )
                assert "vault.item.reveal" in _role_perms(owner_engine, "vault_revealer")
                assert "vault.item.reveal" not in _role_perms(owner_engine, "tenant_admin")

            tid_a, tid_b = uuid.uuid4(), uuid.uuid4()
            item_a, item_b = uuid.uuid4(), uuid.uuid4()
            with owner_engine.begin() as c:
                c.execute(
                    text("INSERT INTO tenant (id, slug, name) VALUES (:i, 't-va', 'VA')"),
                    {"i": tid_a},
                )
                c.execute(
                    text("INSERT INTO tenant (id, slug, name) VALUES (:i, 't-vb', 'VB')"),
                    {"i": tid_b},
                )
                for cur_tid, cur_item, cur_name in (
                    (tid_a, item_a, "item-a"),
                    (tid_b, item_b, "item-b"),
                ):
                    c.execute(
                        text(
                            "INSERT INTO vault_item "
                            "(id, tenant_id, kind, name, nonce, ciphertext, wrapped_dek, key_ref, created_by) "
                            "VALUES (:id, :t, 'api_key', :n, :nonce, :ct, :dek, 'env:v1', :u)"
                        ),
                        {
                            "id": cur_item,
                            "t": cur_tid,
                            "n": cur_name,
                            "nonce": b"0" * 12,
                            "ct": b"1" * 32,
                            "dek": b"2" * 60,
                            "u": actor,
                        },
                    )

            # RLS isolation across tenants on vault_item.
            with app_engine.connect() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                assert c.execute(text("SELECT count(*) FROM vault_item")).scalar() == 1
                assert (
                    c.execute(
                        text("SELECT count(*) FROM vault_item WHERE id = :ib"),
                        {"ib": item_b},
                    ).scalar()
                    == 0
                )

            # Cross-tenant composite FK rejection on vault_grant and vault_access_log.
            with pytest.raises(DBAPIError), owner_engine.begin() as c:
                c.execute(
                    text(
                        "INSERT INTO vault_grant "
                        "(tenant_id, item_id, principal_id, justification, requested_by, expires_at) "
                        "VALUES (:tb, :ia, :u, 'cross-tenant test', :u, now() + interval '1 hour')"
                    ),
                    {"tb": tid_b, "ia": item_a, "u": actor},
                )
            with pytest.raises(DBAPIError), owner_engine.begin() as c:
                c.execute(
                    text(
                        "INSERT INTO vault_access_log (tenant_id, item_id, actor_id, action) "
                        "VALUES (:tb, :ia, :u, 'reveal')"
                    ),
                    {"tb": tid_b, "ia": item_a, "u": actor},
                )

            # Exact 10-value vault_access_log.action CHECK constraint.
            valid_actions = (
                "created",
                "rotated",
                "reveal",
                "grant_requested",
                "grant_approved",
                "grant_denied",
                "direct_granted",
                "grant_revoked",
                "grant_expired",
                "archived",
            )
            with app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                for act in valid_actions:
                    c.execute(
                        text(
                            "INSERT INTO vault_access_log (tenant_id, item_id, actor_id, action) "
                            "VALUES (:t, :i, :u, :a)"
                        ),
                        {"t": tid_a, "i": item_a, "u": actor, "a": act},
                    )
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO vault_access_log (tenant_id, item_id, actor_id, action) "
                        "VALUES (:t, :i, :u, 'invalid_action')"
                    ),
                    {"t": tid_a, "i": item_a, "u": actor},
                )

            # Append-only vault_access_log: trust_app cannot UPDATE, DELETE, or disable triggers.
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(text("UPDATE vault_access_log SET action = 'reveal'"))
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(text("DELETE FROM vault_access_log"))
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text(
                        "ALTER TABLE vault_access_log "
                        "DISABLE TRIGGER trg_vault_access_log_immutable"
                    )
                )
        finally:
            app_engine.dispose()


def test_0007_downgrade_to_0006_and_reupgrade_preserves_0006_state() -> None:
    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0007")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0007"
            tables_0007 = set(
                c.execute(
                    text(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                        "AND tablename IN ('prompt_template','ai_job','ai_result','ai_review',"
                        "'ai_quota_counter','ai_usage_ledger','document_extraction','document_chunk')"
                    )
                ).scalars()
            )
            assert len(tables_0007) == 8

        command.downgrade(cfg, "0006")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0006"
            remaining = list(
                c.execute(
                    text(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                        "AND tablename IN ('prompt_template','ai_job','ai_result','ai_review',"
                        "'ai_quota_counter','ai_usage_ledger','document_extraction','document_chunk')"
                    )
                ).scalars()
            )
            assert remaining == []

        command.upgrade(cfg, "0007")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0007"


def test_0008_upgrade_downgrade_reupgrade_and_catalogue_parity() -> None:
    expected_tables = {
        "retention_rule",
        "processing_record",
        "legal_hold",
        "legal_hold_event",
        "privacy_request",
        "privacy_request_event",
        "deletion_assessment",
        "compliance_control",
        "evidence_item",
    }
    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0008")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0008"
            tables = set(
                c.execute(
                    text(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                        "AND tablename = ANY(:t)"
                    ),
                    {"t": list(expected_tables)},
                ).scalars()
            )
            assert tables == expected_tables
            assert (
                c.execute(
                    text("SELECT to_regclass('public.uq_retention_rule_active_key')")
                ).scalar()
                == "uq_retention_rule_active_key"
            )
            perms = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert (
            perms
            == set(PERMISSIONS)
            - DOCUMENT_0021_PERMS
            - AI_PLAN_0036_PERMS
            - GRC_0037_PERMS
            - PRIVACY_0038_PERMS
            - LINK_0041_PERMS
            - WORKFLOW_0042_PERMS
        )
        for role_key, (_, expected) in ROLES.items():
            assert (
                _role_perms(engine, role_key)
                == set(expected)
                - DOCUMENT_0021_PERMS
                - AI_PLAN_0036_PERMS
                - GRC_0037_PERMS
                - PRIVACY_0038_PERMS
                - LINK_0041_PERMS
                - WORKFLOW_0042_PERMS
            ), role_key

        # Explicit least-privilege checks
        ta_perms = _role_perms(engine, "tenant_admin")
        assert {"privacy.read", "privacy.request.manage"} <= ta_perms
        assert {
            "privacy.hold.manage",
            "privacy.retention.manage",
            "privacy.inventory.manage",
            "privacy.evidence.manage",
        }.isdisjoint(ta_perms)
        assert PRIVACY_0008_PERMS | {"privacy.request.manage"} <= _role_perms(
            engine, "compliance_officer"
        )
        auditor_priv = {p for p in _role_perms(engine, "auditor") if p.startswith("privacy.")}
        assert auditor_priv == {"privacy.read"}
        ext_priv = {p for p in _role_perms(engine, "external_vendor") if p.startswith("privacy.")}
        assert ext_priv == set()

        # Downgrade to 0007 removes 0008 tables and 0008-owned permissions only, preserving privacy.request.manage
        command.downgrade(cfg, "0007")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0007"
            remaining = list(
                c.execute(
                    text(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                        "AND tablename = ANY(:t)"
                    ),
                    {"t": list(expected_tables)},
                ).scalars()
            )
            assert remaining == []
            perms_0007 = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert PRIVACY_0008_PERMS.isdisjoint(perms_0007)
        assert "privacy.request.manage" in perms_0007
        assert "privacy.request.manage" in _role_perms(engine, "tenant_admin")
        assert "privacy.request.manage" in _role_perms(engine, "compliance_officer")

        # Re-upgrade to 0008
        command.upgrade(cfg, "0008")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0008"
        for role_key, (_, expected) in ROLES.items():
            assert (
                _role_perms(engine, role_key)
                == set(expected)
                - DOCUMENT_0021_PERMS
                - AI_PLAN_0036_PERMS
                - GRC_0037_PERMS
                - PRIVACY_0038_PERMS
                - LINK_0041_PERMS
                - WORKFLOW_0042_PERMS
            ), role_key


def test_0008_permission_seeding_fails_fast_on_preexisting_keys() -> None:
    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0007")
        with engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO permission (key, description) "
                    "VALUES ('privacy.read', 'pre-existing conflict')"
                )
            )
        with pytest.raises(RuntimeError, match="pre-existing permissions"):
            command.upgrade(cfg, "0008")

        # Atomic failure: no partial 0008 tables or permissions remain, privacy.request.manage untouched
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0007"
            assert c.execute(text("SELECT to_regclass('public.privacy_request')")).scalar() is None
            perms = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert "privacy.hold.manage" not in perms
        assert "privacy.request.manage" in perms
        assert "privacy.request.manage" in _role_perms(engine, "tenant_admin")

    # Pre-existing system-role mapping conflict also fails fast atomically
    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0007")
        with engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO permission (key, description) "
                    "VALUES ('privacy.hold.manage', 'pre-existing')"
                )
            )
            c.execute(
                text(
                    "INSERT INTO role_permission (role_id, permission_key) "
                    "SELECT id, 'privacy.hold.manage' FROM role "
                    "WHERE key = 'tenant_admin' AND tenant_id IS NULL"
                )
            )
        with pytest.raises(RuntimeError):
            command.upgrade(cfg, "0008")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0007"
            assert "privacy.read" not in set(
                c.execute(text("SELECT key FROM permission")).scalars()
            )
        assert "privacy.request.manage" in _role_perms(engine, "tenant_admin")


def test_0008_rls_fks_triggers_grants_and_constraints() -> None:
    import json
    import uuid

    from sqlalchemy.exc import DBAPIError

    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0008")
        tid_a, tid_b = uuid.uuid4(), uuid.uuid4()
        actor = uuid.uuid4()
        with engine.begin() as c:
            c.execute(
                text("INSERT INTO tenant (id, slug, name) VALUES (:id, 't-a', 'Tenant A')"),
                {"id": tid_a},
            )
            c.execute(
                text("INSERT INTO tenant (id, slug, name) VALUES (:id, 't-b', 'Tenant B')"),
                {"id": tid_b},
            )

        app_engine = create_engine(engine.url.set(username="trust_app", password="disposable-pw"))
        try:
            # 1. Retention rule anchor_event, partial unique active index, and RLS
            rule_1, rule_2 = uuid.uuid4(), uuid.uuid4()
            with app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO retention_rule "
                        "(id, tenant_id, rule_key, version, module_scope, data_class, anchor_event, "
                        "retention_days, action, priority, effective_from, status, created_by, created_at) "
                        "VALUES (:id, :t, 'forms-std', 1, 'forms', 'submission', 'submission_decided', "
                        "365, 'archive', 100, now(), 'active', :u, now())"
                    ),
                    {"id": rule_1, "t": tid_a, "u": actor},
                )
            # Duplicate active rule_key for same tenant fails partial unique index
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO retention_rule "
                        "(id, tenant_id, rule_key, version, module_scope, data_class, anchor_event, "
                        "retention_days, action, priority, effective_from, status, created_by, created_at) "
                        "VALUES (:id, :t, 'forms-std', 2, 'forms', 'submission', 'submission_decided', "
                        "365, 'archive', 100, now(), 'active', :u, now())"
                    ),
                    {"id": rule_2, "t": tid_a, "u": actor},
                )
            # Tenant B cannot see Tenant A's rule
            with app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_b)},
                )
                assert c.execute(text("SELECT count(*) FROM retention_rule")).scalar() == 0
            # trust_app cannot DELETE from mutable tables
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(text("DELETE FROM retention_rule WHERE id = :id"), {"id": rule_1})

            # 2. legal_hold 3-state scope: 3 positive + 3 negative
            hold_1 = uuid.uuid4()
            with app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO legal_hold "
                        "(id, tenant_id, hold_code, scope_module, reason_code, reason, status, placed_by, placed_at) "
                        "VALUES (:id, :t, 'HOLD-1', 'all', 'LITIGATION', 'Active hold', 'active', :u, now())"
                    ),
                    {"id": hold_1, "t": tid_a, "u": actor},
                )
                c.execute(
                    text(
                        "INSERT INTO legal_hold "
                        "(id, tenant_id, hold_code, scope_module, scope_subject_id, reason_code, reason, status, placed_by, placed_at) "
                        "VALUES (:id, :t, 'HOLD-2', 'vendors', :sid, 'LITIGATION', 'Vendor hold', 'active', :u, now())"
                    ),
                    {"id": uuid.uuid4(), "t": tid_a, "sid": uuid.uuid4(), "u": actor},
                )
                c.execute(
                    text(
                        "INSERT INTO legal_hold "
                        "(id, tenant_id, hold_code, scope_module, scope_subject_ref, reason_code, reason, status, placed_by, placed_at) "
                        "VALUES (:id, :t, 'HOLD-3', 'all', 'vendor:123', 'LITIGATION', 'Ref hold', 'active', :u, now())"
                    ),
                    {"id": uuid.uuid4(), "t": tid_a, "u": actor},
                )
            # Negative: both populated, whitespace ref, and scope_module='all' with scope_subject_id
            for params in (
                {"c": "BAD-1", "m": "vendors", "sid": uuid.uuid4(), "sref": "vendor:1"},
                {"c": "BAD-2", "m": "all", "sid": None, "sref": "   "},
                {"c": "BAD-3", "m": "all", "sid": uuid.uuid4(), "sref": None},
            ):
                with pytest.raises(DBAPIError), app_engine.begin() as c:
                    c.execute(
                        text("SELECT set_config('app.tenant_id', :t, true)"),
                        {"t": str(tid_a)},
                    )
                    c.execute(
                        text(
                            "INSERT INTO legal_hold "
                            "(id, tenant_id, hold_code, scope_module, scope_subject_id, scope_subject_ref, "
                            "reason_code, reason, status, placed_by, placed_at) "
                            "VALUES (:id, :t, :c, :m, :sid, :sref, 'LITIGATION', 'Bad', 'active', :u, now())"
                        ),
                        {"id": uuid.uuid4(), "t": tid_a, "u": actor, **params},
                    )

            # 3. Append-only triggers (legal_hold_event & privacy_request_event) + ON DELETE RESTRICT
            ev_hold = uuid.uuid4()
            with app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO legal_hold_event "
                        "(id, tenant_id, hold_id, event_type, actor_id, actor_kind, reason_code, scope_snapshot_json, occurred_at) "
                        "VALUES (:id, :t, :hid, 'placed', :u, 'human', 'LITIGATION', '{}'::jsonb, now())"
                    ),
                    {"id": ev_hold, "t": tid_a, "hid": hold_1, "u": actor},
                )
            with pytest.raises(DBAPIError), engine.begin() as c:
                c.execute(
                    text("UPDATE legal_hold_event SET reason_code = 'OTHER' WHERE id = :id"),
                    {"id": ev_hold},
                )
            with pytest.raises(DBAPIError), engine.begin() as c:
                c.execute(text("DELETE FROM tenant WHERE id = :t"), {"t": tid_a})

            # 4. privacy_request guarded CASE & JSONB constraints + LEGAL_HOLD_ACTIVE
            req_id = uuid.uuid4()
            valid_scope = json.dumps(
                {
                    "mode": "manual_documented",
                    "modules_covered": ["vendors"],
                    "actions_recorded": [
                        {
                            "module": "vendors",
                            "action_taken": "exported",
                            "record_count": 1,
                            "manual_ticket_ref": "DSAR-1",
                        }
                    ],
                    "hold_checked": True,
                    "blocking_hold_ids": [],
                }
            )
            # Negative: LEGAL_HOLD_ACTIVE in received
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO privacy_request "
                        "(id, tenant_id, request_number, kind, subject_ref, status, reason_code, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'DSAR-BAD-1', 'access', 'vendor:1', 'received', 'LEGAL_HOLD_ACTIVE', :u, now(), now())"
                    ),
                    {"id": uuid.uuid4(), "t": tid_a, "u": actor},
                )
            # Negative: legal_hold_blocked=TRUE on non-erasure
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO privacy_request "
                        "(id, tenant_id, request_number, kind, subject_ref, status, legal_hold_blocked, blocking_hold_ids, "
                        "reason_code, outcome_reason, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'DSAR-BAD-2', 'access', 'vendor:1', 'rejected', true, :bh, "
                        "'LEGAL_HOLD_ACTIVE', 'Blocked', :u, now(), now())"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "t": tid_a,
                        "bh": json.dumps([str(hold_1)]),
                        "u": actor,
                    },
                )
            # Negative: blocking_hold_ids mismatch with fulfilment_scope_json
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO privacy_request "
                        "(id, tenant_id, request_number, kind, subject_ref, status, identity_verified_by, identity_verified_at, "
                        "verification_method, legal_hold_blocked, blocking_hold_ids, fulfilment_scope_json, "
                        "fulfilment_evidence_ref, reason_code, outcome_reason, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'DSAR-BAD-3', 'erasure', 'vendor:1', 'partially_fulfilled', :u, now(), "
                        "'signed_request', true, :bh, CAST(:scope AS jsonb), :eref, 'LEGAL_HOLD_ACTIVE', 'Hold', :u, now(), now())"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "t": tid_a,
                        "bh": json.dumps([str(hold_1)]),
                        "scope": valid_scope,
                        "eref": f"evidence:{uuid.uuid4()}",
                        "u": actor,
                    },
                )
            # Positive closed fulfilled + deletion_assessment dry_run=TRUE + evidence_item scan gate
            with app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO privacy_request "
                        "(id, tenant_id, request_number, kind, subject_ref, status, identity_verified_by, identity_verified_at, "
                        "verification_method, fulfilment_scope_json, fulfilment_evidence_ref, closed_outcome, closed_at, "
                        "created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'DSAR-OK-1', 'access', 'vendor:1', 'closed', :u, now(), "
                        "'signed_request', CAST(:scope AS jsonb), :eref, 'fulfilled', now(), :u, now(), now())"
                    ),
                    {
                        "id": req_id,
                        "t": tid_a,
                        "scope": valid_scope,
                        "eref": f"evidence:{uuid.uuid4()}",
                        "u": actor,
                    },
                )
                # DSAR-only evidence (control_id NULL) with clean scan succeeds
                c.execute(
                    text(
                        "INSERT INTO evidence_item "
                        "(id, tenant_id, privacy_request_id, title, evidence_type, storage_key, file_name, media_type, "
                        "byte_size, sha256, scan_status, status, collected_by, collected_at, verified_by, verified_at, created_at) "
                        "VALUES (:id, :t, :rid, 'Proof', 'uploaded_file', 't/k', 'p.pdf', 'application/pdf', "
                        "12, repeat('a', 64), 'clean', 'verified', :u, now(), :u, now(), now())"
                    ),
                    {"id": uuid.uuid4(), "t": tid_a, "rid": req_id, "u": actor},
                )
            # Negative: deletion_assessment dry_run = false rejected
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO deletion_assessment "
                        "(id, tenant_id, scope_module, subject_ref, dry_run, blocking_hold_ids, conflict_rule_ids, "
                        "status, summary_json, assessed_at, created_by, created_at) "
                        "VALUES (:id, :t, 'all', '*', false, '[]'::jsonb, '[]'::jsonb, "
                        "'awaiting_owner_consumer', '{}'::jsonb, now(), :u, now())"
                    ),
                    {"id": uuid.uuid4(), "t": tid_a, "u": actor},
                )
            # Negative: cross-tenant composite FK on evidence_item rejected
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_b)},
                )
                c.execute(
                    text(
                        "INSERT INTO evidence_item "
                        "(id, tenant_id, privacy_request_id, title, evidence_type, scan_status, status, "
                        "collected_by, collected_at, created_at) "
                        "VALUES (:id, :t, :rid, 'Cross', 'system_attestation', 'not_applicable', 'collected', :u, now(), now())"
                    ),
                    {"id": uuid.uuid4(), "t": tid_b, "rid": req_id, "u": actor},
                )

            # 5. Append-only DELETE on legal_hold_event & UPDATE/DELETE on privacy_request_event
            ev_req = uuid.uuid4()
            ctrl_id = uuid.uuid4()
            with app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO privacy_request_event "
                        "(id, tenant_id, request_id, from_status, to_status, actor_id, actor_kind, "
                        "action, metadata_json, occurred_at) "
                        "VALUES (:id, :t, :rid, 'fulfilled', 'closed', :u, 'human', 'close', '{}'::jsonb, now())"
                    ),
                    {"id": ev_req, "t": tid_a, "rid": req_id, "u": actor},
                )
                c.execute(
                    text(
                        "INSERT INTO processing_record "
                        "(id, tenant_id, record_key, name, purpose, lawful_basis, data_categories, "
                        "data_subjects, data_classification, owner_department, retention_rule_id, "
                        "status, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'ROPA-1', 'Vendor Data', 'Onboarding', 'contract', "
                        "'[\"contact\"]'::jsonb, '[\"vendor\"]'::jsonb, 'internal', 'Legal', :rr, "
                        "'active', :u, now(), now())"
                    ),
                    {"id": uuid.uuid4(), "t": tid_a, "rr": rule_1, "u": actor},
                )
                c.execute(
                    text(
                        "INSERT INTO compliance_control "
                        "(id, tenant_id, control_code, framework, title, description, status, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'CTRL-1', 'GDPR', 'Access', 'Control desc', 'implemented', :u, now(), now())"
                    ),
                    {"id": ctrl_id, "t": tid_a, "u": actor},
                )
                c.execute(
                    text(
                        "INSERT INTO deletion_assessment "
                        "(id, tenant_id, privacy_request_id, retention_rule_id, scope_module, subject_ref, "
                        "dry_run, blocking_hold_ids, conflict_rule_ids, status, summary_json, assessed_at, created_by, created_at) "
                        "VALUES (:id, :t, :rid, :rr, 'forms', 'forms:11111111-1111-4111-8111-111111111111', "
                        "true, '[]'::jsonb, '[]'::jsonb, 'awaiting_owner_consumer', '{}'::jsonb, now(), :u, now())"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "t": tid_a,
                        "rid": req_id,
                        "rr": rule_1,
                        "u": actor,
                    },
                )

            with pytest.raises(DBAPIError), engine.begin() as c:
                c.execute(text("DELETE FROM legal_hold_event WHERE id = :id"), {"id": ev_hold})
            with pytest.raises(DBAPIError), engine.begin() as c:
                c.execute(
                    text("UPDATE privacy_request_event SET action = 'tamper' WHERE id = :id"),
                    {"id": ev_req},
                )
            with pytest.raises(DBAPIError), engine.begin() as c:
                c.execute(
                    text("DELETE FROM privacy_request_event WHERE id = :id"),
                    {"id": ev_req},
                )

            # 6. All remaining closed_outcome negative & positive cases
            partial_scope = json.dumps(
                {
                    "mode": "manual_documented",
                    "modules_covered": ["vendors"],
                    "actions_recorded": [
                        {
                            "module": "vendors",
                            "action_taken": "partial",
                            "record_count": 0,
                            "manual_ticket_ref": "DSAR-2",
                        }
                    ],
                    "hold_checked": True,
                    "blocking_hold_ids": [str(hold_1)],
                }
            )
            with app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_a)},
                )
                c.execute(
                    text(
                        "INSERT INTO privacy_request "
                        "(id, tenant_id, request_number, kind, subject_ref, status, identity_verified_by, identity_verified_at, "
                        "verification_method, legal_hold_blocked, blocking_hold_ids, fulfilment_scope_json, "
                        "fulfilment_evidence_ref, reason_code, outcome_reason, closed_outcome, closed_at, "
                        "created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'DSAR-OK-PARTIAL', 'erasure', 'vendor:1', 'closed', :u, now(), "
                        "'signed_request', true, :bh, CAST(:scope AS jsonb), :eref, 'LEGAL_HOLD_ACTIVE', "
                        "'Active hold', 'partially_fulfilled', now(), :u, now(), now())"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "t": tid_a,
                        "bh": json.dumps([str(hold_1)]),
                        "scope": partial_scope,
                        "eref": f"evidence:{uuid.uuid4()}",
                        "u": actor,
                    },
                )
                c.execute(
                    text(
                        "INSERT INTO privacy_request "
                        "(id, tenant_id, request_number, kind, subject_ref, status, legal_hold_blocked, blocking_hold_ids, "
                        "reason_code, outcome_reason, closed_outcome, closed_at, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'DSAR-OK-REJECT', 'erasure', 'vendor:1', 'closed', true, :bh, "
                        "'LEGAL_HOLD_ACTIVE', 'Blocked by hold', 'rejected', now(), :u, now(), now())"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "t": tid_a,
                        "bh": json.dumps([str(hold_1)]),
                        "u": actor,
                    },
                )

            # Negative closed_outcome cases: NULL closed_outcome, unsupported closed_outcome,
            # fulfilled without ref/scope, partially_fulfilled without outcome_reason, rejected without reason_code/outcome_reason
            bad_closed_sqls = [
                (
                    (
                        "INSERT INTO privacy_request (id, tenant_id, request_number, kind, subject_ref, status, "
                        "closed_outcome, closed_at, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'C-BAD-1', 'access', 'vendor:1', 'closed', NULL, now(), :u, now(), now())"
                    ),
                    {},
                ),
                (
                    (
                        "INSERT INTO privacy_request (id, tenant_id, request_number, kind, subject_ref, status, "
                        "closed_outcome, closed_at, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'C-BAD-2', 'access', 'vendor:1', 'closed', 'unknown', now(), :u, now(), now())"
                    ),
                    {},
                ),
                (
                    (
                        "INSERT INTO privacy_request (id, tenant_id, request_number, kind, subject_ref, status, "
                        "identity_verified_by, identity_verified_at, verification_method, fulfilment_scope_json, "
                        "closed_outcome, closed_at, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'C-BAD-3', 'access', 'vendor:1', 'closed', :u, now(), 'signed_request', "
                        "CAST(:scope AS jsonb), 'fulfilled', now(), :u, now(), now())"
                    ),
                    {"scope": valid_scope},
                ),
                (
                    (
                        "INSERT INTO privacy_request (id, tenant_id, request_number, kind, subject_ref, status, "
                        "identity_verified_by, identity_verified_at, verification_method, fulfilment_evidence_ref, "
                        "closed_outcome, closed_at, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'C-BAD-4', 'access', 'vendor:1', 'closed', :u, now(), 'signed_request', "
                        ":eref, 'fulfilled', now(), :u, now(), now())"
                    ),
                    {"eref": f"evidence:{uuid.uuid4()}"},
                ),
                (
                    (
                        "INSERT INTO privacy_request (id, tenant_id, request_number, kind, subject_ref, status, "
                        "identity_verified_by, identity_verified_at, verification_method, fulfilment_evidence_ref, "
                        "fulfilment_scope_json, closed_outcome, closed_at, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'C-BAD-5', 'access', 'vendor:1', 'closed', :u, now(), 'signed_request', "
                        ":eref, CAST(:scope AS jsonb), 'partially_fulfilled', now(), :u, now(), now())"
                    ),
                    {"eref": f"evidence:{uuid.uuid4()}", "scope": valid_scope},
                ),
                (
                    (
                        "INSERT INTO privacy_request (id, tenant_id, request_number, kind, subject_ref, status, "
                        "outcome_reason, closed_outcome, closed_at, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'C-BAD-6', 'access', 'vendor:1', 'closed', 'No code', 'rejected', now(), :u, now(), now())"
                    ),
                    {},
                ),
                (
                    (
                        "INSERT INTO privacy_request (id, tenant_id, request_number, kind, subject_ref, status, "
                        "reason_code, closed_outcome, closed_at, created_by, created_at, updated_at) "
                        "VALUES (:id, :t, 'C-BAD-7', 'access', 'vendor:1', 'closed', 'DUPLICATE_REQUEST', 'rejected', now(), :u, now(), now())"
                    ),
                    {},
                ),
            ]
            for sql, extra in bad_closed_sqls:
                with pytest.raises(DBAPIError), app_engine.begin() as c:
                    c.execute(
                        text("SELECT set_config('app.tenant_id', :t, true)"),
                        {"t": str(tid_a)},
                    )
                    c.execute(text(sql), {"id": uuid.uuid4(), "t": tid_a, "u": actor, **extra})

            # 7. RLS isolation across ALL 9 Privacy & Compliance tables for Tenant B
            with app_engine.begin() as c:
                c.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tid_b)},
                )
                for tbl in (
                    "retention_rule",
                    "processing_record",
                    "legal_hold",
                    "legal_hold_event",
                    "privacy_request",
                    "privacy_request_event",
                    "deletion_assessment",
                    "compliance_control",
                    "evidence_item",
                ):
                    assert c.execute(text(f"SELECT count(*) FROM {tbl}")).scalar() == 0, tbl
        finally:
            app_engine.dispose()


def test_0008_advisory_lock_and_retention_activation_concurrency() -> None:
    import threading
    import uuid

    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0008")
        tid = uuid.uuid4()
        actor = uuid.uuid4()
        r1, r2, r3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        with engine.begin() as c:
            c.execute(
                text("INSERT INTO tenant (id, slug, name) VALUES (:id, 't-conc', 'Tenant Conc')"),
                {"id": tid},
            )
            c.execute(
                text(
                    "INSERT INTO retention_rule "
                    "(id, tenant_id, rule_key, version, module_scope, data_class, anchor_event, "
                    "retention_days, action, priority, effective_from, status, created_by, created_at) "
                    "VALUES "
                    "(:r1, :t, 'k1', 1, 'forms', 'submission', 'submission_decided', 30, 'archive', 100, now(), 'active', :u, now()), "
                    "(:r2, :t, 'k1', 2, 'forms', 'submission', 'submission_decided', 60, 'archive', 100, now(), 'draft', :u, now()), "
                    "(:r3, :t, 'k1', 3, 'forms', 'submission', 'submission_decided', 90, 'archive', 100, now(), 'draft', :u, now())"
                ),
                {"r1": r1, "r2": r2, "r3": r3, "t": tid, "u": actor},
            )

        lock_key = f"{tid}:privacy_hold_retention"
        a_locked = threading.Event()
        b_started = threading.Event()
        results: dict[str, object] = {}

        def worker_b() -> None:
            with engine.begin() as cb:
                b_pid = cb.execute(text("SELECT pg_backend_pid()")).scalar()
                results["b_pid"] = b_pid
                b_started.set()
                cb.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})
                cb.execute(
                    text(
                        "SELECT id FROM retention_rule WHERE tenant_id = :t AND rule_key = 'k1' "
                        "ORDER BY id ASC FOR UPDATE"
                    ),
                    {"t": tid},
                )
                ts_b = cb.execute(text("SELECT clock_timestamp()")).scalar()
                cb.execute(
                    text(
                        "UPDATE retention_rule SET effective_to = :ts, status = 'superseded' WHERE id = :r2"
                    ),
                    {"ts": ts_b, "r2": r2},
                )
                cb.execute(
                    text(
                        "UPDATE retention_rule SET effective_from = :ts, status = 'active' WHERE id = :r3"
                    ),
                    {"ts": ts_b, "r3": r3},
                )
                results["ts_b"] = ts_b

        with engine.begin() as ca:
            ca.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})
            ca.execute(
                text(
                    "SELECT id FROM retention_rule WHERE tenant_id = :t AND rule_key = 'k1' "
                    "ORDER BY id ASC FOR UPDATE"
                ),
                {"t": tid},
            )
            ts_a = ca.execute(text("SELECT clock_timestamp()")).scalar()
            results["ts_a"] = ts_a
            a_locked.set()

            tb = threading.Thread(target=worker_b, daemon=True)
            tb.start()
            assert b_started.wait(timeout=5.0)
            # Deterministically wait until PostgreSQL reports worker_b blocked on advisory lock
            with engine.connect() as probe:
                for _ in range(100):
                    wait_ev = probe.execute(
                        text("SELECT wait_event FROM pg_stat_activity WHERE pid = :p"),
                        {"p": results["b_pid"]},
                    ).scalar()
                    if wait_ev == "advisory":
                        break
                    threading.Event().wait(0.02)

            ca.execute(
                text(
                    "UPDATE retention_rule SET effective_to = :ts, status = 'superseded' WHERE id = :r1"
                ),
                {"ts": ts_a, "r1": r1},
            )
            ca.execute(
                text(
                    "UPDATE retention_rule SET effective_from = :ts, status = 'active' WHERE id = :r2"
                ),
                {"ts": ts_a, "r2": r2},
            )
        tb.join(timeout=10.0)
        assert not tb.is_alive()

        ts_a = results["ts_a"]
        ts_b = results["ts_b"]
        assert ts_b > ts_a  # type: ignore[operator]
        with engine.connect() as c:
            at_a = c.execute(
                text(
                    "SELECT id FROM retention_rule WHERE tenant_id = :t AND rule_key = 'k1' "
                    "AND effective_from <= :as_of AND (effective_to IS NULL OR :as_of < effective_to)"
                ),
                {"t": tid, "as_of": ts_a},
            ).scalar()
            at_b = c.execute(
                text(
                    "SELECT id FROM retention_rule WHERE tenant_id = :t AND rule_key = 'k1' "
                    "AND effective_from <= :as_of AND (effective_to IS NULL OR :as_of < effective_to)"
                ),
                {"t": tid, "as_of": ts_b},
            ).scalar()
            active_ids = list(
                c.execute(
                    text(
                        "SELECT id FROM retention_rule WHERE tenant_id = :t AND rule_key = 'k1' AND status = 'active'"
                    ),
                    {"t": tid},
                ).scalars()
            )
        assert at_a == r2
        assert at_b == r3
        assert active_ids == [r3]


def test_0033_0034_workflow_and_negotiation_round_upgrade_rls_and_downgrade() -> None:
    import uuid

    from sqlalchemy import create_engine, inspect
    from sqlalchemy.exc import DBAPIError

    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0032")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0032"
            assert c.execute(text("SELECT to_regclass('public.workflow')")).scalar() is None
            assert (
                c.execute(text("SELECT to_regclass('public.contract_negotiation_round')")).scalar()
                is None
            )

        command.upgrade(cfg, "0034")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0034"
            assert c.execute(text("SELECT to_regclass('public.workflow')")).scalar() == "workflow"
            assert (
                c.execute(text("SELECT to_regclass('public.contract_negotiation_round')")).scalar()
                == "contract_negotiation_round"
            )
            insp = inspect(c)
            wf_task_cols = {col["name"] for col in insp.get_columns("workflow_task")}
            assert {"workflow_id", "name", "required_for_state"}.issubset(wf_task_cols)
            cols = {col["name"] for col in insp.get_columns("contract_negotiation_round")}
            assert cols == {
                "id",
                "tenant_id",
                "contract_id",
                "round_no",
                "title",
                "status",
                "initiated_by",
                "initiated_by_label",
                "summary",
                "closed_at",
                "closed_by",
                "created_at",
                "updated_at",
            }
            for tbl in ("workflow", "contract_negotiation_round"):
                rls = c.execute(
                    text(
                        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                        "WHERE relname = :tbl"
                    ),
                    {"tbl": tbl},
                ).one()
                assert rls.relrowsecurity is True and rls.relforcerowsecurity is True

        ta, tb = uuid.uuid4(), uuid.uuid4()
        va, vb = uuid.uuid4(), uuid.uuid4()
        ca, cb = uuid.uuid4(), uuid.uuid4()
        ua, ub = uuid.uuid4(), uuid.uuid4()
        with engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO tenant (id, slug, name) VALUES (:ta, 'nr-a', 'NR A'), (:tb, 'nr-b', 'NR B')"
                ),
                {"ta": ta, "tb": tb},
            )
            c.execute(
                text(
                    "INSERT INTO contract (id, tenant_id, vendor_id, title, contract_type, owner_id, created_by) "
                    "VALUES (:ca, :ta, :va, 'C A', 'msa', :ua, :ua), (:cb, :tb, :vb, 'C B', 'msa', :ub, :ub)"
                ),
                {
                    "ca": ca,
                    "ta": ta,
                    "va": va,
                    "ua": ua,
                    "cb": cb,
                    "tb": tb,
                    "vb": vb,
                    "ub": ub,
                },
            )

        app_url = engine.url.set(username="trust_app", password="disposable-pw")
        app_engine = create_engine(app_url, future=True)
        try:
            with app_engine.begin() as c:
                c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(ta)})
                c.execute(
                    text(
                        "INSERT INTO contract_negotiation_round "
                        "(tenant_id, contract_id, round_no, title, initiated_by) "
                        "VALUES (:t, :cid, 1, 'Round A1', :u)"
                    ),
                    {"t": ta, "cid": ca, "u": ua},
                )
            with app_engine.begin() as c:
                c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tb)})
                c.execute(
                    text(
                        "INSERT INTO contract_negotiation_round "
                        "(tenant_id, contract_id, round_no, title, initiated_by) "
                        "VALUES (:t, :cid, 1, 'Round B1', :u)"
                    ),
                    {"t": tb, "cid": cb, "u": ub},
                )
                assert (
                    c.execute(text("SELECT count(*) FROM contract_negotiation_round")).scalar() == 1
                )
                assert (
                    c.execute(
                        text(
                            "SELECT count(*) FROM contract_negotiation_round WHERE tenant_id = :t"
                        ),
                        {"t": ta},
                    ).scalar()
                    == 0
                )
                updated = c.execute(
                    text(
                        "UPDATE contract_negotiation_round SET title = 'Tamper' WHERE tenant_id = :t"
                    ),
                    {"t": ta},
                ).rowcount
                assert updated == 0
            with pytest.raises(DBAPIError), app_engine.begin() as c:
                c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(ta)})
                c.execute(
                    text(
                        "INSERT INTO contract_negotiation_round "
                        "(tenant_id, contract_id, round_no, title, initiated_by) "
                        "VALUES (:t, :cid, 2, 'Cross', :u)"
                    ),
                    {"t": tb, "cid": cb, "u": ub},
                )
        finally:
            app_engine.dispose()

        command.downgrade(cfg, "0032")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0032"
            assert c.execute(text("SELECT to_regclass('public.workflow')")).scalar() is None
            assert (
                c.execute(text("SELECT to_regclass('public.contract_negotiation_round')")).scalar()
                is None
            )

        command.upgrade(cfg, "0034")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0034"
            assert c.execute(text("SELECT to_regclass('public.workflow')")).scalar() == "workflow"
            assert (
                c.execute(text("SELECT to_regclass('public.contract_negotiation_round')")).scalar()
                == "contract_negotiation_round"
            )


def test_0035_grants_delete_on_contract_approval_only_and_is_reversible() -> None:
    """0004 left trust_app without DELETE, yet re-submitting a contract deletes stage rows."""

    def can_delete(c, table: str) -> bool:  # type: ignore[no-untyped-def]
        return bool(
            c.execute(
                text("SELECT has_table_privilege('trust_app', :t, 'DELETE')"), {"t": table}
            ).scalar()
        )

    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0034")
        with engine.connect() as c:
            assert can_delete(c, "contract_approval") is False  # the reported defect

        command.upgrade(cfg, "0035")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0035"
            assert can_delete(c, "contract_approval") is True
            # least privilege: no other 0004 table was widened
            for table in ("contract", "contract_version", "contract_comment", "signature_request"):
                assert can_delete(c, table) is False

        command.downgrade(cfg, "0034")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0034"
            assert can_delete(c, "contract_approval") is False

        command.upgrade(cfg, "head")
        with engine.connect() as c:
            assert can_delete(c, "contract_approval") is True


def test_0042_workflow_task_read_mirrors_document_read_and_is_reversible() -> None:
    def holders(c, perm: str) -> set:  # type: ignore[no-untyped-def]
        rows = c.execute(
            text("SELECT role_id FROM role_permission WHERE permission_key = :p"), {"p": perm}
        )
        return {r for (r,) in rows}

    with _disposable_postgres() as (engine, cfg):
        command.upgrade(cfg, "0041")
        with engine.connect() as c:
            doc_holders = holders(c, "document.read")
            assert doc_holders
            assert holders(c, "workflow.task.read") == set()

        command.upgrade(cfg, "0042")
        with engine.connect() as c:
            assert holders(c, "workflow.task.read") == doc_holders  # nobody gains or loses access
            assert holders(c, "document.read") == doc_holders  # document.read is untouched

        command.downgrade(cfg, "0041")
        with engine.connect() as c:
            assert holders(c, "workflow.task.read") == set()
            assert (
                c.execute(
                    text("SELECT count(*) FROM permission WHERE key = 'workflow.task.read'")
                ).scalar_one()
                == 0
            )
            assert holders(c, "document.read") == doc_holders

        command.upgrade(cfg, "0042")
        with engine.connect() as c:
            assert holders(c, "workflow.task.read") == doc_holders


def test_alembic_history_has_a_single_head_0042() -> None:
    from alembic.script import ScriptDirectory

    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    assert ScriptDirectory.from_config(cfg).get_heads() == ["0042"]
