"""Shared fixtures.

Database tests use an isolated PostgreSQL:
  * default: an ephemeral Testcontainers PostgreSQL (needs a running Docker daemon);
  * TRUST_TEST_USE_COMPOSE=1: the compose stack from `.env` (already migrated by `make migrate`).
Test naming: tests/<layer>/test_<subject>.py, functions test_<behaviour>_<expected>.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Every test under tests/integration is an integration test.

    CI selects with `-m integration`; relying on each file to declare the marker let 13 tests
    (cross-tenant isolation, vault MFA replay, SSRF) be silently deselected.
    """
    integration_dir = Path(__file__).resolve().parent / "integration"
    for item in items:
        if integration_dir in Path(str(item.path)).resolve().parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(autouse=True)
def _clean_settings_cache() -> Iterator[None]:
    from trust.shared.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@dataclass
class Databases:
    owner: Engine  # migrations / owner role
    app: Engine  # runtime role: non-owner, RLS enforced
    owner_url: str
    app_url: str


def _run_migrations(owner_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    os.environ["TRUST_MIGRATION_DATABASE_URL"] = owner_url
    from trust.shared.settings import get_settings

    get_settings.cache_clear()
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(cfg, "head")


def _ensure_app_role(owner: Engine, password: str) -> None:
    with owner.begin() as c:
        exists = c.execute(text("SELECT 1 FROM pg_roles WHERE rolname='trust_app'")).scalar()
        if not exists:
            c.execute(
                text(
                    f"CREATE ROLE trust_app LOGIN PASSWORD '{password}' "
                    "NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
                )
            )
        c.execute(text("GRANT USAGE ON SCHEMA public TO trust_app"))


@pytest.fixture(scope="session")
def databases() -> Iterator[Databases]:
    if os.environ.get("TRUST_TEST_USE_COMPOSE") == "1":
        owner_url = os.environ["TRUST_MIGRATION_DATABASE_URL"]
        app_url = os.environ["TRUST_DATABASE_URL"]
        owner = create_engine(owner_url)
        app = create_engine(app_url, pool_size=1, max_overflow=0)
        yield Databases(owner, app, owner_url, app_url)
        owner.dispose()
        app.dispose()
        return

    try:
        from testcontainers.postgres import PostgresContainer

        container = PostgresContainer("postgres:17-alpine", driver="psycopg")
        container.start()
    except Exception as exc:
        if os.environ.get("CI"):
            # In CI a missing database is an infrastructure failure, never a silent skip.
            pytest.fail(f"no Docker/PostgreSQL available for integration tests in CI: {exc}")
        pytest.skip(f"no Docker/PostgreSQL available for integration tests: {exc}")

    try:
        owner_url = container.get_connection_url()
        owner = create_engine(owner_url)
        app_password = "test-" + uuid.uuid4().hex
        _ensure_app_role(owner, app_password)
        _run_migrations(owner_url)
        base = owner.url
        app_url = base.set(username="trust_app", password=app_password).render_as_string(
            hide_password=False
        )
        # pool_size=1/max_overflow=0 forces every request to reuse ONE physical connection,
        # which is the worst case for tenant-context leakage.
        app = create_engine(app_url, pool_size=1, max_overflow=0)
        yield Databases(owner, app, owner_url, app_url)
        owner.dispose()
        app.dispose()
    finally:
        container.stop()
