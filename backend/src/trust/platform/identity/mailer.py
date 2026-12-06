"""Outbound email port. Development backends write to log or disk; production uses SMTP."""

from __future__ import annotations

import logging
import smtplib
import ssl
import uuid
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Protocol

log = logging.getLogger("trust.mailer")


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    body: str


class Mailer(Protocol):
    def send(self, email: Email) -> None: ...


class LogMailer:
    """Logs only recipient and subject; bodies carry tokens and must never reach logs."""

    def send(self, email: Email) -> None:
        log.info("mail (not delivered, dev log backend) to=%s subject=%s", email.to, email.subject)


class FileMailer:
    def __init__(self, directory: str) -> None:
        self._dir = Path(directory)

    def send(self, email: Email) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / f"{uuid.uuid4().hex}.txt"
        path.write_text(f"To: {email.to}\nSubject: {email.subject}\n\n{email.body}\n", "utf-8")


class SmtpMailer:
    """Cloud-agnostic SMTP delivery (supports STARTTLS and authenticated relays)."""

    def __init__(
        self,
        *,
        host: str,
        port: int = 587,
        username: str | None = None,
        password: str | None = None,
        from_address: str = "no-reply@rooman-trust.local",
        use_tls: bool = True,
        timeout: float = 10.0,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._from_address = from_address
        self._use_tls = use_tls
        self._timeout = timeout

    def send(self, email: Email) -> None:
        msg = EmailMessage()
        msg["From"] = self._from_address
        msg["To"] = email.to
        msg["Subject"] = email.subject
        msg.set_content(email.body)
        with smtplib.SMTP(self._host, self._port, timeout=self._timeout) as client:
            if self._use_tls:
                client.starttls(context=ssl.create_default_context())
            if self._username and self._password:
                client.login(self._username, self._password)
            client.send_message(msg)
        log.info("mail delivered via smtp to=%s subject=%s", email.to, email.subject)


class CapturingMailer:
    """Test double."""

    def __init__(self) -> None:
        self.sent: list[Email] = []

    def send(self, email: Email) -> None:
        self.sent.append(email)


def build_mailer(
    backend: str,
    file_dir: str,
    *,
    smtp_host: str | None = None,
    smtp_port: int = 587,
    smtp_username: str | None = None,
    smtp_password: str | None = None,
    smtp_from_address: str = "no-reply@rooman-trust.local",
    smtp_use_tls: bool = True,
) -> Mailer:
    if backend == "file":
        return FileMailer(file_dir)
    if backend == "smtp":
        if not smtp_host:
            raise ValueError("smtp_host is required for smtp mailer backend")
        return SmtpMailer(
            host=smtp_host,
            port=smtp_port,
            username=smtp_username,
            password=smtp_password,
            from_address=smtp_from_address,
            use_tls=smtp_use_tls,
        )
    return LogMailer()
