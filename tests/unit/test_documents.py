"""Unit tests for Step 18.3 Documents extraction, chunking, limits, and Vault exclusion."""

from __future__ import annotations

import io
import uuid

import pytest
from pypdf import PdfWriter

from trust.modules.documents.access import MultiModuleDocumentAccessPort
from trust.modules.documents.extractor import (
    ExtractionFailed,
    ExtractionLimits,
    PageText,
    chunk_pages,
    extract_pages,
)
from trust.shared.ai_ports import ActorSnapshot
from trust.shared.errors import Forbidden, ValidationFailed
from trust.shared.files import PayloadTooLarge, UnsupportedMedia


def _blank_pdf_bytes(num_pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_text_extraction_and_deterministic_chunking() -> None:
    text = " ".join(f"word{i}" for i in range(400))
    pages = extract_pages(text.encode("utf-8"), "text/plain")
    assert len(pages) == 1
    assert pages[0].page_no == 1

    lim = ExtractionLimits(chunk_chars=200, chunk_overlap=40)
    c1 = chunk_pages(pages, limits=lim)
    c2 = chunk_pages(pages, limits=lim)
    assert c1 == c2
    assert len(c1) > 1
    assert c1[0].ordinal == 0
    assert c1[0].page_no == 1
    assert c1[0].section_label == "page-1"


def test_unsupported_malformed_and_size_limits() -> None:
    # Oversized rejected
    with pytest.raises(PayloadTooLarge):
        extract_pages(b"a" * 50, "text/plain", limits=ExtractionLimits(max_bytes=10))

    # Content type mismatch rejected
    with pytest.raises(UnsupportedMedia):
        extract_pages(b"plain utf8 text", "application/pdf")

    # Malformed PDF rejected
    with pytest.raises(ExtractionFailed):
        extract_pages(b"%PDF-1.4\ncorrupt-payload", "application/pdf")

    # Blank/scanned PDF (no extractable text) rejected cleanly
    with pytest.raises(ExtractionFailed):
        extract_pages(_blank_pdf_bytes(2), "application/pdf")

    # Image OCR disabled -> ExtractionFailed
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
    with pytest.raises(ExtractionFailed):
        extract_pages(png, "image/png")

    # Max text chars enforced
    pages = extract_pages(b"x" * 500, "text/plain", limits=ExtractionLimits(max_text_chars=120))
    assert len(pages[0].text) == 120

    # Chunk pages skips empty whitespace
    assert chunk_pages([PageText(page_no=1, text="   \n  ")]) == []


def test_multi_module_access_port_blocks_vault_and_unknown() -> None:
    port = MultiModuleDocumentAccessPort()
    actor = ActorSnapshot(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"vendor.read"}),
    )
    with pytest.raises(Forbidden):
        port.register("vault", lambda *_: None)  # type: ignore[arg-type,return-value]
    with pytest.raises(Forbidden):
        port.authorize_and_get_released(actor, "vault", uuid.uuid4())
    with pytest.raises(ValidationFailed):
        port.authorize_and_get_released(actor, "unknown_mod", uuid.uuid4())


def test_encrypted_pdf_and_time_budget_fail_safely() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("secret-pw")
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(ExtractionFailed, match="encrypted"):
        extract_pages(buf.getvalue(), "application/pdf")

    # Time budget exceeded
    with pytest.raises(ExtractionFailed, match="time budget"):
        extract_pages(
            _blank_pdf_bytes(1),
            "application/pdf",
            limits=ExtractionLimits(max_seconds=-1.0),
        )
