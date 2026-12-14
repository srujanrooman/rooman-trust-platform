"""Render Alertmanager configuration from alertmanager.yml.tmpl without exposing SMTP secrets."""

from __future__ import annotations

import argparse
import logging
import os
import re
from collections.abc import Mapping
from pathlib import Path
from string import Template

log = logging.getLogger("trust.monitoring.render_alertmanager")

REQUIRED_VARS = ("ROOMAN_SMTP_HOST", "ROOMAN_ALERT_FROM", "ROOMAN_ALERT_TO")
_HOST_PORT_RE = re.compile(r"^[A-Za-z0-9.-]+:\d{1,5}$")


def render_alertmanager_config(
    template_text: str,
    env: Mapping[str, str],
    *,
    strict: bool = True,
) -> str:
    """Substitute Alertmanager environment variables safely and validate host:port format."""
    defaults = {
        "ROOMAN_SMTP_HOST": "smtp.internal.rooman:587",
        "ROOMAN_ALERT_FROM": "alerts@rooman-trust.local",
        "ROOMAN_ALERT_TO": "ops@rooman-trust.local",
        "ROOMAN_SMTP_USER": "",
        "ROOMAN_SMTP_PASSWORD": "",
    }
    values: dict[str, str] = {}
    missing: list[str] = []
    for key, default in defaults.items():
        raw = (env.get(key) or "").strip()
        if not raw:
            if strict and key in REQUIRED_VARS:
                missing.append(key)
            raw = default
        if any(ch in raw for ch in ("\r", "\n", '"')):
            raise ValueError(f"invalid characters in {key}")
        values[key] = raw

    if missing:
        raise ValueError(f"missing required Alertmanager SMTP variables: {', '.join(missing)}")

    if not _HOST_PORT_RE.match(values["ROOMAN_SMTP_HOST"]):
        raise ValueError("ROOMAN_SMTP_HOST must be in host:port format (e.g. smtp.internal.rooman:587)")

    rendered = Template(template_text).safe_substitute(values)
    log.info(
        "rendered alertmanager config smarthost=%s from=%s to=%s auth_configured=%s",
        values["ROOMAN_SMTP_HOST"],
        values["ROOMAN_ALERT_FROM"],
        values["ROOMAN_ALERT_TO"],
        bool(values["ROOMAN_SMTP_USER"] and values["ROOMAN_SMTP_PASSWORD"]),
    )
    return rendered


def main() -> int:
    parser = argparse.ArgumentParser(description="Render Alertmanager configuration")
    parser.add_argument(
        "--template",
        default=str(Path(__file__).with_name("alertmanager.yml.tmpl")),
    )
    parser.add_argument(
        "--output",
        default=str(Path(__file__).with_name("alertmanager.yml")),
    )
    parser.add_argument("--allow-defaults", action="store_true")
    args = parser.parse_args()

    tmpl = Path(args.template).read_text(encoding="utf-8")
    rendered = render_alertmanager_config(tmpl, os.environ, strict=not args.allow_defaults)
    Path(args.output).write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
