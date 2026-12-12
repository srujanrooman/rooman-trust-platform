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


class MailDeliveryError(RuntimeError):
    """Raised when SMTP delivery fails; distinguishes permanent bounces from transient errors."""

    def __init__(
        self,
        message: str,
        *,
        permanent: bool,
        smtp_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.permanent = permanent
        self.smtp_code = smtp_code


class SmtpMailer:
    """Cloud-agnostic SMTP delivery (supports STARTTLS, implicit TLS/SSL, and bounded retries)."""

    def __init__(
        self,
        *,
        host: str,
        port: int = 587,
        username: str | None = None,
        password: str | None = None,
        from_address: str = "no-reply@rooman-trust.local",
        use_tls: bool = True,
        use_ssl: bool = False,
        max_retries: int = 2,
        timeout: float = 10.0,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._from_address = from_address
        self._use_tls = use_tls
        self._use_ssl = use_ssl
        self._max_retries = max(0, max_retries)
        self._timeout = timeout

    def _deliver_once(self, msg: EmailMessage) -> None:
        if self._use_ssl:
            with smtplib.SMTP_SSL(
                self._host,
                self._port,
                timeout=self._timeout,
                context=ssl.create_default_context(),
            ) as client:
                if self._username and self._password:
                    client.login(self._username, self._password)
                client.send_message(msg)
            return

        with smtplib.SMTP(self._host, self._port, timeout=self._timeout) as client:
            if self._use_tls:
                client.starttls(context=ssl.create_default_context())
            if self._username and self._password:
                client.login(self._username, self._password)
            client.send_message(msg)

    def send(self, email: Email) -> None:
        msg = EmailMessage()
        msg["From"] = self._from_address
        msg["To"] = email.to
        msg["Subject"] = email.subject
        msg.set_content(email.body)

        attempts = self._max_retries + 1
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                self._deliver_once(msg)
                log.info(
                    "mail delivered via smtp to=%s subject=%s attempt=%d",
                    email.to,
                    email.subject,
                    attempt,
                )
                return
            except smtplib.SMTPAuthenticationError as exc:
                log.error(
                    "mail smtp authentication failed to=%s code=%s",
                    email.to,
                    exc.smtp_code,
                )
                raise MailDeliveryError(
                    "SMTP authentication failed",
                    permanent=True,
                    smtp_code=exc.smtp_code,
                ) from exc
            except smtplib.SMTPRecipientsRefused as exc:
                codes = [code for code, _ in exc.recipients.values()]
                is_perm = bool(codes) and all(c >= 500 for c in codes)
                log.warning(
                    "mail smtp recipient refused to=%s codes=%s permanent=%s",
                    email.to,
                    codes,
                    is_perm,
                )
                if is_perm or attempt >= attempts:
                    raise MailDeliveryError(
                        "SMTP recipient refused",
                        permanent=is_perm,
                        smtp_code=codes[0] if codes else None,
                    ) from exc
                last_exc = exc
            except smtplib.SMTPResponseException as exc:
                is_perm = 500 <= exc.smtp_code < 600
                log.warning(
                    "mail smtp response error to=%s code=%s permanent=%s attempt=%d/%d",
                    email.to,
                    exc.smtp_code,
                    is_perm,
                    attempt,
                    attempts,
                )
                if is_perm or attempt >= attempts:
                    raise MailDeliveryError(
                        f"SMTP error {exc.smtp_code}",
                        permanent=is_perm,
                        smtp_code=exc.smtp_code,
                    ) from exc
                last_exc = exc
            except (smtplib.SMTPException, OSError) as exc:
                log.warning(
                    "mail smtp transient failure to=%s error=%s attempt=%d/%d",
                    email.to,
                    type(exc).__name__,
                    attempt,
                    attempts,
                )
                last_exc = exc
                if attempt >= attempts:
                    raise MailDeliveryError(
                        f"SMTP delivery failed after {attempts} attempts",
                        permanent=False,
                    ) from exc
        raise MailDeliveryError("SMTP delivery failed", permanent=False) from last_exc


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
    smtp_use_ssl: bool = False,
    smtp_max_retries: int = 2,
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
            use_ssl=smtp_use_ssl,
            max_retries=smtp_max_retries,
        )
    return LogMailer()
