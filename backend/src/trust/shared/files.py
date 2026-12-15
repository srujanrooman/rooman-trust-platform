"""Upload validation, minimal scanning and text extraction.

IMPORTANT: `SignatureScanner` is NOT a malware engine. It catches the EICAR test string and a
few active-content markers so the quarantine -> scan -> release workflow is real and testable.
A genuine AV engine (e.g. ClamAV) behind the same `Scanner` interface is required before any
production use. Files are never executed or rendered by the server.
"""

from __future__ import annotations

import io
import re
import socket
import struct
from dataclasses import dataclass
from typing import Protocol

from pypdf import PdfReader

from trust.shared.errors import DomainError, ValidationFailed
from trust.shared.settings import Settings

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
_FILENAME_SAFE = re.compile(r"[^A-Za-z0-9._ -]")


class UnsupportedMedia(DomainError):
    status = 415
    code = "UNSUPPORTED_MEDIA_TYPE"
    title = "Unsupported file type"


class PayloadTooLarge(DomainError):
    status = 413
    code = "PAYLOAD_TOO_LARGE"
    title = "File too large"


class MalwareScannerUnavailable(DomainError):
    status = 503
    code = "MALWARE_SCANNER_UNAVAILABLE"
    title = "Malware scanner unavailable"


def safe_filename(name: str | None) -> str:
    base = (name or "document").replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = _FILENAME_SAFE.sub("_", base).lstrip(".")[:120]
    return base or "document"


def sniff_content_type(data: bytes) -> str:
    """Decide the type from content, never from the client-supplied header or extension."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if b"\x00" not in data[:4096]:
        try:
            data[:65536].decode("utf-8")
            return "text/plain"
        except UnicodeDecodeError:
            pass
    raise UnsupportedMedia("only PDF, PNG, JPEG and UTF-8 text files are accepted")


def validate_upload(data: bytes, max_bytes: int, *, allow_images: bool = True) -> str:
    if not data:
        raise ValidationFailed("file is empty")
    if len(data) > max_bytes:
        raise PayloadTooLarge(f"file exceeds {max_bytes} bytes")
    ctype = sniff_content_type(data)
    if not allow_images and ctype.startswith("image/"):
        raise UnsupportedMedia("only PDF and UTF-8 text files are accepted")
    return ctype


@dataclass(frozen=True)
class ScanVerdict:
    clean: bool
    detail: str


class Scanner(Protocol):
    def scan(self, data: bytes, content_type: str) -> ScanVerdict: ...


class SignatureScanner:
    _ACTIVE = (b"/JavaScript", b"/JS ", b"/Launch", b"/OpenAction", b"/EmbeddedFile")

    def scan(self, data: bytes, content_type: str) -> ScanVerdict:
        if EICAR in data:
            return ScanVerdict(False, "test signature detected (EICAR)")
        if content_type == "application/pdf":
            for marker in self._ACTIVE:
                if marker in data:
                    return ScanVerdict(False, f"active content marker {marker.decode().strip()}")
        return ScanVerdict(True, "no signature matched (minimal scanner)")


class ClamAvScanner:
    """Scan bytes with clamd INSTREAM. Connection failures never produce a clean verdict."""

    def __init__(self, host: str, port: int = 3310, timeout: float = 10.0) -> None:
        self.host, self.port, self.timeout = host, port, timeout

    def scan(self, data: bytes, content_type: str) -> ScanVerdict:
        del content_type
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as conn:
                conn.settimeout(self.timeout)
                conn.sendall(b"zINSTREAM\0")
                for offset in range(0, len(data), 65536):
                    chunk = data[offset : offset + 65536]
                    conn.sendall(struct.pack("!I", len(chunk)) + chunk)
                conn.sendall(b"\0\0\0\0")
                response = bytearray()
                while len(response) < 4096:
                    part = conn.recv(4096 - len(response))
                    if not part:
                        break
                    response.extend(part)
                    if b"\0" in part or b"\n" in part:
                        break
        except OSError as exc:
            raise MalwareScannerUnavailable() from exc
        result = bytes(response).split(b"\0", 1)[0].strip()
        if result == b"stream: OK":
            return ScanVerdict(True, "ClamAV clean")
        if result.startswith(b"stream: ") and result.endswith(b" FOUND"):
            return ScanVerdict(False, result.decode("utf-8", errors="replace")[:200])
        raise MalwareScannerUnavailable("ClamAV scan did not return a valid verdict")


def scanner_for(settings: Settings) -> Scanner:
    if settings.malware_scanner == "clamav":
        if not settings.clamav_host:
            raise ValueError("ClamAV host is required")
        return ClamAvScanner(
            settings.clamav_host,
            settings.clamav_port,
            settings.clamav_timeout_seconds,
        )
    return SignatureScanner()


def extract_text(data: bytes, content_type: str) -> str | None:
    """Plain text for analysis, or None when it needs manual review (images, scans)."""
    if content_type == "text/plain":
        return data.decode("utf-8", errors="replace")[:200_000]
    if content_type == "application/pdf":
        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((page.extract_text() or "") for page in reader.pages[:30])
        except Exception:  # noqa: BLE001 - malformed PDFs must not break the pipeline
            return None
        return text[:200_000] if text.strip() else None
    return None
