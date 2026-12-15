"""Tenant-isolation foundation (SEC-04, ADR-003/019): RLS, role privileges, pool safety."""

import uuid
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from trust.shared.db import tenant_session, unscoped_session

pytestmark = pytest.mark.integration


def _make_tenant(databases, slug: str | None = None) -> uuid.UUID:  # type: ignore[no-untyped-def]
    tid = uuid.uuid4()
    with databases.owner.begin() as c:
        c.execute(
            text("INSERT INTO tenant (id, slug, name) VALUES (:i, :s, :n)"),
            {"i": tid, "s": slug or f"t-{tid.hex[:12]}", "n": "Test"},
        )
    return tid


def _audit(session, tid: uuid.UUID) -> None:  # type: ignore[no-untyped-def]
    session.execute(
        text(
            "INSERT INTO audit_event (tenant_id, actor_kind, action, resource_kind, outcome,"
            " correlation_id) VALUES (:t, 'system', 'probe', 'probe', 'ok', 'cid-12345')"
        ),
        {"t": tid},
    )


def test_migration_applied_and_runtime_role_is_unprivileged(databases) -> None:  # type: ignore[no-untyped-def]
    with databases.owner.connect() as c:
        assert (
            c.execute(text("SELECT version_num FROM alembic_version")).scalar()
            == ScriptDirectory(
                str(Path(__file__).resolve().parents[2] / "backend" / "migrations")
            ).get_current_head()
        )
        role = c.execute(
            text(
                "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname='trust_app'"
            )
        ).one()
        assert role.rolsuper is False and role.rolbypassrls is False
        owner_of = c.execute(
            text("SELECT tableowner FROM pg_tables WHERE tablename='audit_event'")
        ).scalar()
        assert owner_of != "trust_app"


def test_rls_enabled_and_forced_on_all_tenant_tables(databases) -> None:  # type: ignore[no-untyped-def]
    tables = (
        "outbox_event",
        "inbox_processed",
        "audit_event",
        "vendor_eligibility_cache",
        "contract_template",
        "clause_library_item",
        "contract",
        "contract_version",
        "contract_party",
        "contract_clause",
        "contract_comment",
        "contract_approval",
        "signature_request",
        "contract_obligation",
        "contract_ai_suggestion",
        "form",
        "form_version",
        "form_submission",
        "form_submission_history",
        "form_attachment",
        "form_ai_suggestion",
        "vault_item",
        "vault_grant",
        "vault_access_log",
        "ai_job",
        "ai_result",
        "ai_review",
        "ai_quota_counter",
        "ai_usage_ledger",
        "document_extraction",
        "document_chunk",
    )
    with databases.owner.connect() as c:
        rows = c.execute(
            text(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname = ANY(:tables)"
            ),
            {"tables": list(tables)},
        ).all()
    assert len(rows) == len(tables)
    assert all(r.relrowsecurity and r.relforcerowsecurity for r in rows)


def test_tenant_sees_only_own_rows(databases) -> None:  # type: ignore[no-untyped-def]
    a, b = _make_tenant(databases), _make_tenant(databases)
    with tenant_session(a, databases.app) as s:
        _audit(s, a)
    with tenant_session(b, databases.app) as s:
        _audit(s, b)
        assert s.execute(text("SELECT count(*) FROM audit_event")).scalar() == 1
        assert (
            s.execute(
                text("SELECT count(*) FROM audit_event WHERE tenant_id=:a"), {"a": a}
            ).scalar()
            == 0
        )


def test_no_tenant_context_returns_no_rows(databases) -> None:  # type: ignore[no-untyped-def]
    a = _make_tenant(databases)
    with tenant_session(a, databases.app) as s:
        _audit(s, a)
    with unscoped_session(databases.app) as s:
        assert s.execute(text("SELECT count(*) FROM audit_event")).scalar() == 0


def test_cannot_write_rows_for_another_tenant(databases) -> None:  # type: ignore[no-untyped-def]
    a, b = _make_tenant(databases), _make_tenant(databases)
    with (
        pytest.raises((DBAPIError, ProgrammingError)),
        tenant_session(a, databases.app) as s,
    ):
        _audit(s, b)  # WITH CHECK must reject


def test_pool_connection_does_not_leak_tenant_context(databases) -> None:  # type: ignore[no-untyped-def]
    """pool_size=1, max_overflow=0: A and B necessarily share one physical connection."""
    a, b = _make_tenant(databases), _make_tenant(databases)
    with tenant_session(a, databases.app) as s:
        _audit(s, a)
    with unscoped_session(databases.app) as s:  # reuses A's connection, no context set
        assert s.execute(
            text("SELECT current_setting('app.tenant_id', true)")
        ).scalar() in (
            "",
            None,
        )
        assert s.execute(text("SELECT count(*) FROM audit_event")).scalar() == 0
    with tenant_session(b, databases.app) as s:
        assert s.execute(text("SELECT count(*) FROM audit_event")).scalar() == 0


def test_context_cleared_after_exception_and_rollback(databases) -> None:  # type: ignore[no-untyped-def]
    a = _make_tenant(databases)
    with pytest.raises(RuntimeError), tenant_session(a, databases.app):
        raise RuntimeError("boom")
    with unscoped_session(databases.app) as s:
        assert s.execute(
            text("SELECT current_setting('app.tenant_id', true)")
        ).scalar() in (
            "",
            None,
        )


def test_audit_event_is_append_only_for_runtime_role(databases) -> None:  # type: ignore[no-untyped-def]
    a = _make_tenant(databases)
    with tenant_session(a, databases.app) as s:
        _audit(s, a)
    with (
        pytest.raises((DBAPIError, ProgrammingError)),
        tenant_session(a, databases.app) as s,
    ):
        s.execute(text("UPDATE audit_event SET action='tampered'"))
    with (
        pytest.raises((DBAPIError, ProgrammingError)),
        tenant_session(a, databases.app) as s,
    ):
        s.execute(text("DELETE FROM audit_event"))
