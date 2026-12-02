"""Database engine and tenant-scoped sessions.

Tenant isolation foundation: the application connects as a non-owner role without
BYPASSRLS; every tenant-scoped unit of work runs in ONE transaction that sets the
tenant with a transaction-local setting (set_config(..., true)). The setting is
discarded automatically at COMMIT/ROLLBACK, so a pooled connection can never carry
a tenant context into the next request.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session

from trust.shared.settings import Settings, get_settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def make_engine(url: str, settings: Settings | None = None) -> Engine:
    s = settings or get_settings()
    return create_engine(
        url,
        pool_size=s.db_pool_size,
        max_overflow=s.db_max_overflow,
        pool_pre_ping=True,
        pool_reset_on_return="rollback",
    )


@lru_cache
def get_engine() -> Engine:
    """Runtime engine (non-owner, RLS enforced)."""
    return make_engine(get_settings().database_url.get_secret_value())


def _set_context(session: Session, tenant_id: uuid.UUID | None, user_id: uuid.UUID | None) -> None:
    # set_config(..., true) is transaction-local: discarded at COMMIT/ROLLBACK.
    if tenant_id is not None:
        session.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": str(tenant_id)})
    if user_id is not None:
        session.execute(text("SELECT set_config('app.user_id', :v, true)"), {"v": str(user_id)})


@contextmanager
def tenant_session(
    tenant_id: uuid.UUID, engine: Engine | None = None, user_id: uuid.UUID | None = None
) -> Iterator[Session]:
    """One transaction scoped to a tenant (and optionally the acting user).

    Commits on success, rolls back on error.
    """
    eng = engine or get_engine()
    with Session(eng) as session, session.begin():
        _set_context(session, tenant_id, user_id)
        yield session


@contextmanager
def user_session(user_id: uuid.UUID, engine: Engine | None = None) -> Iterator[Session]:
    """Transaction scoped to a user only: sees that user's OWN memberships across tenants
    (the `self_select` RLS policy) and nothing else tenant-owned."""
    eng = engine or get_engine()
    with Session(eng) as session, session.begin():
        _set_context(session, None, user_id)
        yield session


@contextmanager
def unscoped_session(engine: Engine | None = None) -> Iterator[Session]:
    """Session with NO tenant context. Tenant-owned tables return zero rows under RLS.

    Only for platform-level reads of non-tenant tables (e.g. tenant lookup by id).
    """
    eng = engine or get_engine()
    with Session(eng) as session, session.begin():
        yield session


def check_database(engine: Engine | None = None) -> bool:
    eng = engine or get_engine()
    with eng.connect() as conn:
        return conn.execute(text("SELECT 1")).scalar() == 1
