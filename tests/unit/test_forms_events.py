"""Step 16.9 unit tests: Forms worker topology, API subscriptions, and ACK/NACK behavior."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from trust.api.app import create_app
from trust.shared.settings import Settings
from trust.workers import runner
from trust.workers.runner import FORMS_DLQ, FORMS_QUEUE, declare_topology


def test_worker_topology_declares_forms_queue_and_bindings() -> None:
    ch = MagicMock()
    declare_topology(ch)

    declared_queues = [c.args[0] for c in ch.queue_declare.call_args_list]
    assert FORMS_QUEUE in declared_queues
    assert FORMS_DLQ in declared_queues

    bindings = [(c.args[0], c.kwargs.get("routing_key")) for c in ch.queue_bind.call_args_list]
    assert (FORMS_QUEUE, "form.#") in bindings
    assert (FORMS_QUEUE, "vendor.onboarding.#") in bindings


def test_app_registers_forms_event_subscriptions() -> None:
    app = create_app(Settings(_env_file=None, env="test"))
    consumers = {sub.consumer for sub in app.state.ctx.event_subscriptions}
    assert {"contracts.vendor_eligibility", "forms.vendor_observer", "forms.lifecycle"} <= consumers


def test_worker_on_forms_acks_on_success_and_nacks_to_dlq_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ch = MagicMock()
    conn = MagicMock()
    conn.channel.return_value = ch
    callbacks: dict[str, object] = {}

    def _capture_consume(queue: str, cb: object) -> None:
        callbacks[queue] = cb

    ch.basic_consume.side_effect = _capture_consume
    # Exit the run() loop after registering consumers without hitting RabbitMQ or DB.
    monkeypatch.setattr(runner, "get_engine", lambda: MagicMock())
    monkeypatch.setattr(runner, "connect", lambda: conn)
    monkeypatch.setattr(runner, "publish_pending_outbox", lambda _e, _c: 0)
    conn.process_data_events.side_effect = KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        runner.run()

    on_forms = callbacks[FORMS_QUEUE]
    assert callable(on_forms)

    # 1) Successful delivery ACKs only after process_forms_delivery succeeds.
    monkeypatch.setattr(runner, "process_forms_delivery", lambda _e, _b: True)
    on_forms(ch, SimpleNamespace(delivery_tag=11), None, b'{"ok": true}')
    ch.basic_ack.assert_called_once_with(11)
    ch.basic_nack.assert_not_called()

    ch.reset_mock()

    # 2) Failure / malformed payload NACKs with requeue=False (routes to DLQ).
    def _boom(_e: object, _b: bytes) -> bool:
        raise ValueError("malformed payload")

    monkeypatch.setattr(runner, "process_forms_delivery", _boom)
    on_forms(ch, SimpleNamespace(delivery_tag=22), None, b"not-json")
    ch.basic_nack.assert_called_once_with(22, requeue=False)
    ch.basic_ack.assert_not_called()
