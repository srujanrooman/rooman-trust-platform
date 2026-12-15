"""Worker runner: RabbitMQ topology, outbox publisher, and idempotent domain consumers."""

from __future__ import annotations

import json
import logging
import signal
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from types import FrameType

import pika
from pika.adapters.blocking_connection import BlockingChannel
from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from trust.modules.contracts.events import CONSUMER_NAME as CONTRACTS_CONSUMER
from trust.modules.contracts.events import handle_vendor_event
from trust.modules.forms.events import (
    FORMS_LIFECYCLE_CONSUMER,
    FORMS_VENDOR_CONSUMER,
    handle_form_event,
)
from trust.modules.forms.events import handle_vendor_event as handle_forms_vendor_event
from trust.platform.tenancy.models import Tenant
from trust.shared.db import get_engine, tenant_session, unscoped_session
from trust.shared.logging import configure_logging
from trust.shared.outbox import EventEnvelope, OutboxEvent, consume_idempotent
from trust.shared.settings import get_settings
from trust.workers.metrics import WorkerMetrics, start_metrics_server

log = logging.getLogger("trust.worker")

EXCHANGE = "trust.events"
DLX = "trust.dlx"
QUEUE = "trust.bootstrap"
DLQ = "trust.bootstrap.dlq"
CONTRACTS_QUEUE = "trust.contracts"
CONTRACTS_DLQ = "trust.contracts.dlq"
FORMS_QUEUE = "trust.forms"
FORMS_DLQ = "trust.forms.dlq"


def connect() -> pika.BlockingConnection:
    params = pika.URLParameters(get_settings().rabbitmq_url.get_secret_value())
    params.heartbeat = 30
    params.connection_attempts = 5
    params.retry_delay = 2
    return pika.BlockingConnection(params)


def declare_topology(ch: BlockingChannel) -> None:
    ch.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
    ch.exchange_declare(DLX, exchange_type="fanout", durable=True)
    ch.queue_declare(DLQ, durable=True, arguments={"x-queue-type": "quorum"})
    ch.queue_bind(DLQ, DLX)
    ch.queue_declare(
        QUEUE,
        durable=True,
        arguments={"x-queue-type": "quorum", "x-dead-letter-exchange": DLX},
    )
    ch.queue_bind(QUEUE, EXCHANGE, routing_key="bootstrap.#")

    ch.queue_declare(CONTRACTS_DLQ, durable=True, arguments={"x-queue-type": "quorum"})
    ch.queue_bind(CONTRACTS_DLQ, DLX)
    ch.queue_declare(
        CONTRACTS_QUEUE,
        durable=True,
        arguments={"x-queue-type": "quorum", "x-dead-letter-exchange": DLX},
    )
    ch.queue_bind(CONTRACTS_QUEUE, EXCHANGE, routing_key="vendor.onboarding.#")

    ch.queue_declare(FORMS_DLQ, durable=True, arguments={"x-queue-type": "quorum"})
    ch.queue_bind(FORMS_DLQ, DLX)
    ch.queue_declare(
        FORMS_QUEUE,
        durable=True,
        arguments={"x-queue-type": "quorum", "x-dead-letter-exchange": DLX},
    )
    ch.queue_bind(FORMS_QUEUE, EXCHANGE, routing_key="form.#")
    ch.queue_bind(FORMS_QUEUE, EXCHANGE, routing_key="vendor.onboarding.#")


def publish_pending_outbox(engine: Engine, ch: BlockingChannel) -> int:
    """Publish unpublished outbox rows per active tenant to `trust.events`."""
    published = 0
    with unscoped_session(engine) as s:
        tenant_ids = list(s.execute(select(Tenant.id).where(Tenant.status == "active")).scalars())
    now = datetime.now(UTC)
    for tid in tenant_ids:
        with tenant_session(tid, engine) as s:
            rows = (
                s.execute(
                    select(OutboxEvent)
                    .where(OutboxEvent.published_at.is_(None))
                    .order_by(OutboxEvent.created_at)
                    .limit(100)
                )
                .scalars()
                .all()
            )
            for row in rows:
                envelope = {
                    "event_id": str(row.id),
                    "type": row.type,
                    "schema_version": row.schema_version,
                    "tenant_id": str(row.tenant_id),
                    "occurred_at": row.created_at.isoformat(),
                    "correlation_id": row.correlation_id,
                    "data": row.payload,
                }
                ch.basic_publish(
                    EXCHANGE,
                    row.type,
                    json.dumps(envelope).encode(),
                    properties=pika.BasicProperties(
                        delivery_mode=2,
                        content_type="application/json",
                        message_id=str(row.id),
                        correlation_id=row.correlation_id,
                    ),
                )
                row.published_at = now
                published += 1
    return published


def process_contracts_delivery(engine: Engine, body: bytes) -> bool:
    """Parse an event envelope and run the contracts consumer idempotently under RLS."""
    raw = json.loads(body.decode("utf-8"))
    tenant_id = uuid.UUID(str(raw["tenant_id"]))
    event = EventEnvelope(
        event_id=uuid.UUID(str(raw["event_id"])),
        type=str(raw["type"]),
        schema_version=int(raw.get("schema_version", 1)),
        tenant_id=tenant_id,
        payload=dict(raw.get("data", {})),
        correlation_id=str(raw.get("correlation_id", "worker")),
    )
    with unscoped_session(engine) as s:
        t = s.get(Tenant, tenant_id)
        if t is None or t.status != "active":
            return False
    with tenant_session(tenant_id, engine) as s:
        return consume_idempotent(s, CONTRACTS_CONSUMER, event, handle_vendor_event)


def process_forms_delivery(engine: Engine, body: bytes) -> bool:
    """Parse an event envelope and run the Forms consumers idempotently under RLS."""
    raw = json.loads(body.decode("utf-8"))
    tenant_id = uuid.UUID(str(raw["tenant_id"]))
    event = EventEnvelope(
        event_id=uuid.UUID(str(raw["event_id"])),
        type=str(raw["type"]),
        schema_version=int(raw.get("schema_version", 1)),
        tenant_id=tenant_id,
        payload=dict(raw.get("data", {})),
        correlation_id=str(raw.get("correlation_id", "worker")),
    )
    with unscoped_session(engine) as s:
        t = s.get(Tenant, tenant_id)
        if t is None or t.status != "active":
            return False
    with tenant_session(tenant_id, engine) as s:
        if event.type.startswith("vendor.onboarding."):
            return consume_idempotent(s, FORMS_VENDOR_CONSUMER, event, handle_forms_vendor_event)
        if event.type.startswith("form."):
            return consume_idempotent(s, FORMS_LIFECYCLE_CONSUMER, event, handle_form_event)
        return False


def roundtrip_check() -> bool:
    """Publish a probe and consume it back through a private, exclusive queue.

    A dedicated queue is required: the shared bootstrap queue may be consumed by a running
    worker, which would race with (and swallow) the probe message.
    """
    token = uuid.uuid4().hex
    routing_key = f"bootstrap.healthcheck.{token}"
    conn = connect()
    try:
        ch = conn.channel()
        declare_topology(ch)
        probe_queue = str(ch.queue_declare("", exclusive=True, auto_delete=True).method.queue)
        ch.queue_bind(probe_queue, EXCHANGE, routing_key=routing_key)
        ch.confirm_delivery()
        ch.basic_publish(
            EXCHANGE,
            routing_key,
            json.dumps({"token": token}).encode(),
            properties=pika.BasicProperties(delivery_mode=2, content_type="application/json"),
            mandatory=True,
        )
        for _ in range(20):
            method, _props, body = ch.basic_get(probe_queue, auto_ack=True)
            if method is None:
                conn.sleep(0.25)
                continue
            return body is not None and json.loads(body).get("token") == token
        return False
    finally:
        conn.close()


def collect_queue_metrics(engine: Engine, ch: BlockingChannel, metrics: WorkerMetrics) -> None:
    """Collect RabbitMQ queue depths and unpublished/stuck outbox counts."""
    depths: dict[str, int] = {}
    for q in (QUEUE, DLQ, CONTRACTS_QUEUE, CONTRACTS_DLQ, FORMS_QUEUE, FORMS_DLQ):
        try:
            res = ch.queue_declare(q, durable=True, passive=True)
            depths[q] = int(res.method.message_count or 0)
        except Exception:  # noqa: BLE001 - metrics must never crash worker
            depths[q] = -1
    metrics.set_queue_depths(depths, rabbitmq_up=ch.is_open)

    pending = 0
    stuck = 0
    cutoff = datetime.now(UTC) - timedelta(minutes=5)
    with unscoped_session(engine) as s:
        tenant_ids = list(s.execute(select(Tenant.id).where(Tenant.status == "active")).scalars())
    for tid in tenant_ids:
        with tenant_session(tid, engine) as s:
            pending += int(
                s.execute(
                    select(func.count())
                    .select_from(OutboxEvent)
                    .where(OutboxEvent.published_at.is_(None))
                ).scalar()
                or 0
            )
            stuck += int(
                s.execute(
                    select(func.count())
                    .select_from(OutboxEvent)
                    .where(OutboxEvent.published_at.is_(None), OutboxEvent.created_at < cutoff)
                ).scalar()
                or 0
            )
    metrics.set_outbox_stats(pending=pending, stuck=stuck)


def run() -> None:
    configure_logging()
    engine = get_engine()
    metrics = WorkerMetrics()
    metrics_server = start_metrics_server(metrics)
    conn = connect()
    ch = conn.channel()
    declare_topology(ch)
    ch.confirm_delivery()
    ch.basic_qos(prefetch_count=10)
    running = True

    def on_bootstrap(
        channel: BlockingChannel, method: pika.spec.Basic.Deliver, _p: object, body: bytes
    ) -> None:
        t0 = time.perf_counter()
        log.info("bootstrap message", extra={"ctx": {"bytes": len(body)}})
        channel.basic_ack(method.delivery_tag or 0)
        metrics.record_job(QUEUE, success=True, duration_s=time.perf_counter() - t0)

    def on_contracts(
        channel: BlockingChannel, method: pika.spec.Basic.Deliver, _p: object, body: bytes
    ) -> None:
        t0 = time.perf_counter()
        try:
            process_contracts_delivery(engine, body)
            channel.basic_ack(method.delivery_tag or 0)
            metrics.record_job(CONTRACTS_QUEUE, success=True, duration_s=time.perf_counter() - t0)
        except Exception:
            log.exception("contracts consumer error")
            channel.basic_nack(method.delivery_tag or 0, requeue=False)
            metrics.record_job(CONTRACTS_QUEUE, success=False, duration_s=time.perf_counter() - t0)

    def on_forms(
        channel: BlockingChannel, method: pika.spec.Basic.Deliver, _p: object, body: bytes
    ) -> None:
        t0 = time.perf_counter()
        try:
            process_forms_delivery(engine, body)
            channel.basic_ack(method.delivery_tag or 0)
            metrics.record_job(FORMS_QUEUE, success=True, duration_s=time.perf_counter() - t0)
        except Exception:
            log.exception("forms consumer error")
            channel.basic_nack(method.delivery_tag or 0, requeue=False)
            metrics.record_job(FORMS_QUEUE, success=False, duration_s=time.perf_counter() - t0)

    def stop(_signum: int, _frame: FrameType | None) -> None:
        nonlocal running
        running = False
        log.info("worker stopping")
        ch.stop_consuming()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    ch.basic_consume(QUEUE, on_bootstrap)
    ch.basic_consume(CONTRACTS_QUEUE, on_contracts)
    ch.basic_consume(FORMS_QUEUE, on_forms)
    log.info("worker started", extra={"ctx": {"queues": [QUEUE, CONTRACTS_QUEUE, FORMS_QUEUE]}})
    last_sweep = 0.0
    try:
        while running:
            publish_pending_outbox(engine, ch)
            now_mono = time.monotonic()
            if now_mono - last_sweep >= 60.0:
                last_sweep = now_mono
                try:
                    collect_queue_metrics(engine, ch, metrics)
                except Exception:  # noqa: BLE001 - metrics errors must not crash worker loop
                    log.exception("queue metrics collection error")
                try:
                    run_periodic_contract_sweeps(engine)
                except Exception:  # noqa: BLE001 - sweep errors must not crash worker loop
                    log.exception("periodic contract sweep error")
                try:
                    sec_res = run_periodic_security_sweeps(engine)
                    if sec_res.get("alerts_retried"):
                        for _ in range(sec_res["alerts_retried"]):
                            metrics.record_job(
                                "security.alerts", success=True, duration_s=0.0, retried=True
                            )
                except Exception:  # noqa: BLE001 - sweep errors must not crash worker loop
                    log.exception("periodic security sweep error")
            conn.process_data_events(time_limit=1.0)
    finally:
        metrics.up = 0
        metrics_server.shutdown()
        conn.close()


def run_periodic_contract_sweeps(engine: Engine) -> dict[str, int]:
    """Run idempotent contract renewal/expiration/obligation sweeps across active tenants."""
    from trust.modules.contracts.enterprise import run_scheduled_contract_sweeps
    from trust.platform.context import build_context

    ctx = build_context(get_settings(), engine)
    totals = {"auto_renewed": 0, "expired": 0, "renewal_alerts": 0, "obligation_alerts": 0}
    with unscoped_session(engine) as s:
        tenant_ids = list(s.execute(select(Tenant.id).where(Tenant.status == "active")).scalars())
    for tid in tenant_ids:
        res = run_scheduled_contract_sweeps(ctx, tid)
        for k, v in res.items():
            totals[k] = totals.get(k, 0) + v
    return totals


def run_periodic_security_sweeps(engine: Engine) -> dict[str, int]:
    """Run scheduled security audit exports and due alert notification retries across active tenants."""
    from trust.platform.context import build_context
    from trust.platform.security_audit.alerts import retry_due_notifications_for_tenant
    from trust.platform.security_audit.exports import run_scheduled_exports_for_tenant

    ctx = build_context(get_settings(), engine)
    totals = {"exports_executed": 0, "alerts_retried": 0, "alerts_succeeded": 0}
    with unscoped_session(engine) as s:
        tenant_ids = list(s.execute(select(Tenant.id).where(Tenant.status == "active")).scalars())
    for tid in tenant_ids:
        totals["exports_executed"] += run_scheduled_exports_for_tenant(ctx, tid)
        retry_res = retry_due_notifications_for_tenant(ctx, tid, respect_schedule=True)
        totals["alerts_retried"] += retry_res["retried"]
        totals["alerts_succeeded"] += retry_res["succeeded"]
    return totals


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if "--check" in args:
        configure_logging()
        ok = roundtrip_check()
        log.info("rabbitmq roundtrip", extra={"ctx": {"ok": ok}})
        return 0 if ok else 1
    run()
    return 0
