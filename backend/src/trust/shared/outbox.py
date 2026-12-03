"""Outbox and inbox tables plus idempotent event-consumption helpers (ADR-014)."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, PrimaryKeyConstraint, String, exists, func, select, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Mapped, Session, mapped_column

from trust.shared.db import Base, tenant_session


class OutboxEvent(Base):
    __tablename__ = "outbox_event"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    type: Mapped[str] = mapped_column(String(120))
    schema_version: Mapped[int] = mapped_column(Integer, server_default="1")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    correlation_id: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InboxProcessed(Base):
    __tablename__ = "inbox_processed"
    __table_args__ = (PrimaryKeyConstraint("consumer", "event_id", name="pk_inbox_processed"),)

    consumer: Mapped[str] = mapped_column(String(120))
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


@dataclass(frozen=True)
class EventEnvelope:
    event_id: uuid.UUID
    type: str
    schema_version: int
    tenant_id: uuid.UUID
    payload: dict[str, Any]
    correlation_id: str


EventHandler = Callable[[Session, EventEnvelope], None]


@dataclass(frozen=True)
class EventSubscription:
    consumer: str
    type_prefix: str
    handler: EventHandler


def consume_idempotent(
    session: Session,
    consumer: str,
    event: EventEnvelope,
    handler: EventHandler,
) -> bool:
    """Record `(consumer, event.event_id)` in `inbox_processed` and run `handler` once."""
    stmt = (
        pg_insert(InboxProcessed)
        .values(consumer=consumer, event_id=event.event_id, tenant_id=event.tenant_id)
        .on_conflict_do_nothing(index_elements=["consumer", "event_id"])
        .returning(InboxProcessed.event_id)
    )
    inserted = session.execute(stmt).scalar_one_or_none()
    if inserted is None:
        return False
    handler(session, event)
    return True


def dispatch_tenant_outbox(
    engine: Engine,
    tenant_id: uuid.UUID,
    subscriptions: Sequence[EventSubscription],
) -> int:
    """Deliver any outbox events for `tenant_id` not yet recorded in `inbox_processed`."""
    if not subscriptions:
        return 0
    delivered = 0
    with tenant_session(tenant_id, engine) as session:
        for sub in subscriptions:
            already = exists().where(
                InboxProcessed.consumer == sub.consumer,
                InboxProcessed.event_id == OutboxEvent.id,
            )
            rows = (
                session.execute(
                    select(OutboxEvent)
                    .where(
                        OutboxEvent.tenant_id == tenant_id,
                        OutboxEvent.type.startswith(sub.type_prefix),
                        ~already,
                    )
                    .order_by(OutboxEvent.created_at)
                )
                .scalars()
                .all()
            )
            for row in rows:
                env = EventEnvelope(
                    event_id=row.id,
                    type=row.type,
                    schema_version=row.schema_version,
                    tenant_id=row.tenant_id,
                    payload=dict(row.payload),
                    correlation_id=row.correlation_id,
                )
                if consume_idempotent(session, sub.consumer, env, sub.handler):
                    delivered += 1
    return delivered
