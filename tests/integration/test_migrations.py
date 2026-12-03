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


@contextmanager
def _disposable_postgres() -> Iterator[tuple[Engine, Config]]:
    try:
        from testcontainers.postgres import PostgresContainer

        container = PostgresContainer("postgres:17-alpine", driver="psycopg")
        container.start()
    except Exception as exc:  # noqa: BLE001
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
            perms = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert perms == set(PERMISSIONS)
        for role_key, (_, expected) in ROLES.items():
            assert _role_perms(engine, role_key) == set(expected), role_key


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
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0004"
            assert c.execute(text("SELECT to_regclass('public.contract')")).scalar() == "contract"
        for role_key, (_, expected) in ROLES.items():
            assert _role_perms(engine, role_key) == set(expected), role_key
