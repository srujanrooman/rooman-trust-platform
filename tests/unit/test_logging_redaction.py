import json
import logging

from trust.shared.logging import REDACTED, JsonFormatter, redact, redact_text


def test_sensitive_keys_are_redacted_recursively() -> None:
    out = redact(
        {
            "user": "a",
            "password": "x",
            "nested": {"api_key": "k", "ok": 1},
            "tax_id": "9",
        }
    )
    assert out["password"] == REDACTED
    assert out["nested"]["api_key"] == REDACTED
    assert out["tax_id"] == REDACTED
    assert out["user"] == "a" and out["nested"]["ok"] == 1


def test_bearer_tokens_and_url_credentials_are_scrubbed() -> None:
    text = "Authorization: Bearer abc.def.ghi and amqp://trust:hunter2@mq:5672/"
    cleaned = redact_text(text)
    assert "abc.def.ghi" not in cleaned
    assert "hunter2" not in cleaned


def test_json_formatter_redacts_context_and_message() -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "token Bearer zzz", None, None)
    record.ctx = {"secret": "s3cr3t", "keep": "v"}
    payload = json.loads(JsonFormatter().format(record))
    assert "zzz" not in payload["message"]
    assert payload["secret"] == REDACTED
    assert payload["keep"] == "v"
