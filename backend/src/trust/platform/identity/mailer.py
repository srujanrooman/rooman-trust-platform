"""Outbound email port. Development backends write to the log or a local folder only."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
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


class CapturingMailer:
    """Test double."""

    def __init__(self) -> None:
        self.sent: list[Email] = []

    def send(self, email: Email) -> None:
        self.sent.append(email)


def build_mailer(backend: str, file_dir: str) -> Mailer:
    return FileMailer(file_dir) if backend == "file" else LogMailer()
