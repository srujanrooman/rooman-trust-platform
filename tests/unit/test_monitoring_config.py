import logging
from pathlib import Path

import pytest

from infrastructure.monitoring.render_alertmanager import render_alertmanager_config  # type: ignore[import-not-found]


def test_render_alertmanager_requires_smtp_env_vars_in_strict_mode() -> None:
    tmpl = Path("infrastructure/monitoring/alertmanager.yml.tmpl").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="missing required Alertmanager SMTP variables"):
        render_alertmanager_config(tmpl, {}, strict=True)


def test_render_alertmanager_valid_env_and_no_password_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tmpl = Path("infrastructure/monitoring/alertmanager.yml.tmpl").read_text(encoding="utf-8")
    with caplog.at_level(logging.INFO):
        rendered = render_alertmanager_config(
            tmpl,
            {
                "ROOMAN_SMTP_HOST": "mail.rooman.internal:587",
                "ROOMAN_ALERT_FROM": "alerts@rooman.internal",
                "ROOMAN_ALERT_TO": "secops@rooman.internal",
                "ROOMAN_SMTP_USER": "alert-bot",
                "ROOMAN_SMTP_PASSWORD": "SuperSecretSmtpPassword!99",
            },
            strict=True,
        )
    assert 'smtp_smarthost: "mail.rooman.internal:587"' in rendered
    assert "smtp_require_tls: true" in rendered
    assert "SuperSecretSmtpPassword!99" not in caplog.text
