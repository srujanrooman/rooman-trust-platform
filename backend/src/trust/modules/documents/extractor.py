"""Bounded PDF/UTF-8 text extraction and deterministic chunking for `trust.modules.documents`."""

from __future__ import annotations

import io
import time
from dataclasses import dataclass

from pypdf import PdfReader

from trust.shared.errors import DomainError
from trust.shared.files import PayloadTooLarge, UnsupportedMedia, sniff_content_type


class ExtractionFailed(DomainError):
    status = 422
    code = "EXTRACTION_FAILED"
    title = "Document text extraction failed"


@dataclass(frozen=True)
class ExtractionLimits:
    max_bytes: int = 10_485_760
    max_pages: int = 30
    max_text_chars: int = 200_000
    max_seconds: float = 5.0
    chunk_chars: int = 1_000
    chunk_overlap: int = 150
    max_query_chars: int = 300
    max_search_results: int = 25


@dataclass(frozen=True)
class PageText:
    page_no: int
    text: str


@dataclass(frozen=True)
class ChunkDraft:
    ordinal: int
    page_no: int
    section_label: str
    text: str


ENGINE_NAME = "pypdf-text"
ENGINE_VERSION = "1.0"


def extract_pages(
    data: bytes,
    expected_content_type: str,
    *,
    limits: ExtractionLimits | None = None,
) -> list[PageText]:
    """Extract normalized per-page text with strict size, page, and content-type bounds."""
    lim = limits or ExtractionLimits()
    if not data:
        raise ExtractionFailed("document content is empty")
    if len(data) > lim.max_bytes:
        raise PayloadTooLarge(f"document exceeds extraction size limit ({lim.max_bytes} bytes)")

    sniffed = sniff_content_type(data)
    if sniffed != expected_content_type:
        raise UnsupportedMedia(
            f"content type mismatch: expected '{expected_content_type}', detected '{sniffed}'"
        )

    if sniffed.startswith("image/"):
        raise ExtractionFailed("image OCR is not enabled; manual review required")

    if sniffed == "text/plain":
        decoded = data.decode("utf-8", errors="replace").strip()
        if not decoded:
            raise ExtractionFailed("text document contains no readable characters")
        return [PageText(page_no=1, text=decoded[: lim.max_text_chars])]

    if sniffed == "application/pdf":
        started = time.monotonic()
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ExtractionFailed("encrypted or password-protected PDFs are not supported")
            total_pages = len(reader.pages)
        except ExtractionFailed:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ExtractionFailed("malformed or unreadable PDF document") from exc
        if total_pages == 0:
            raise ExtractionFailed("PDF has zero pages")

        pages: list[PageText] = []
        remaining = lim.max_text_chars
        for idx, page in enumerate(reader.pages[: lim.max_pages], start=1):
            if time.monotonic() - started > lim.max_seconds:
                raise ExtractionFailed("document extraction exceeded processing time budget")
            if remaining <= 0:
                break
            try:
                raw_text = (page.extract_text() or "").strip()
            except Exception as exc:  # noqa: BLE001
                raise ExtractionFailed(f"failed extracting text from PDF page {idx}") from exc
            if raw_text:
                clipped = raw_text[:remaining]
                pages.append(PageText(page_no=idx, text=clipped))
                remaining -= len(clipped)
        if not pages:
            raise ExtractionFailed("PDF contains no machine-readable text (scanned PDF)")
        return pages

    raise UnsupportedMedia(f"unsupported content type '{sniffed}'")


def chunk_pages(
    pages: list[PageText],
    *,
    limits: ExtractionLimits | None = None,
) -> list[ChunkDraft]:
    """Deterministically split extracted pages into overlapping, page-anchored chunks."""
    lim = limits or ExtractionLimits()
    step = max(1, lim.chunk_chars - min(lim.chunk_overlap, lim.chunk_chars - 1))
    chunks: list[ChunkDraft] = []
    ordinal = 0
    for p in pages:
        normalized = " ".join(p.text.split())
        if not normalized:
            continue
        start = 0
        while start < len(normalized):
            end = min(len(normalized), start + lim.chunk_chars)
            piece = normalized[start:end].strip()
            if piece:
                chunks.append(
                    ChunkDraft(
                        ordinal=ordinal,
                        page_no=p.page_no,
                        section_label=f"page-{p.page_no}",
                        text=piece,
                    )
                )
                ordinal += 1
            if end >= len(normalized):
                break
            start += step
    return chunks
