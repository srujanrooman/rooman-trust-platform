"""Worker bootstrap: RabbitMQ connectivity, topology, and a bootstrap consumer.

Business consumers (idempotent, tenant-aware) arrive in later steps. This runner
proves broker connectivity, declares the durable topology (topic exchange, DLX,
quorum queue) and can run a publish/consume round trip for health checks.
"""

from __future__ import annotations

import json
import logging
import signal
import sys
import uuid
from types import FrameType

import pika
from pika.adapters.blocking_connection import BlockingChannel

from trust.shared.logging import configure_logging
from trust.shared.settings import get_settings

log = logging.getLogger("trust.worker")

EXCHANGE = "trust.events"
DLX = "trust.dlx"
QUEUE = "trust.bootstrap"
DLQ = "trust.bootstrap.dlq"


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


def run() -> None:
    configure_logging()
    conn = connect()
    ch = conn.channel()
    declare_topology(ch)
    ch.basic_qos(prefetch_count=10)

    def on_message(
        channel: BlockingChannel, method: pika.spec.Basic.Deliver, _p: object, body: bytes
    ) -> None:
        log.info("bootstrap message", extra={"ctx": {"bytes": len(body)}})
        channel.basic_ack(method.delivery_tag or 0)

    def stop(_signum: int, _frame: FrameType | None) -> None:
        log.info("worker stopping")
        ch.stop_consuming()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    ch.basic_consume(QUEUE, on_message)
    log.info("worker started", extra={"ctx": {"queue": QUEUE}})
    try:
        ch.start_consuming()
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if "--check" in args:
        configure_logging()
        ok = roundtrip_check()
        log.info("rabbitmq roundtrip", extra={"ctx": {"ok": ok}})
        return 0 if ok else 1
    run()
    return 0
