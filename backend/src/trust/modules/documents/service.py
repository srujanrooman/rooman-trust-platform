"""Documents service: permission-aware extraction, PostgreSQL FTS indexing, retrieval & invalidation."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.engine import Engine

from trust.modules.documents.extractor import (
    ENGINE_NAME,
    ENGINE_VERSION,
    ExtractionFailed,
    ExtractionLimits,
    PageText,
    chunk_pages,
    extract_pages,
)
from trust.modules.documents.models import DocumentChunk, DocumentExtraction
from trust.platform.audit.service import record_tenant_event
from trust.shared.ai_ports import (
    ActorSnapshot,
    DocumentAccessPort,
    DocumentChunkRef,
    DocumentRetrievalPort,
)
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict
from trust.shared.outbox import OutboxEvent
from trust.shared.storage import ObjectStorePort


def extract_and_index_document(
    engine: Engine,
    objects: ObjectStorePort,
    doc_access: DocumentAccessPort,
    actor: ActorSnapshot,
    source_module: str,
    source_document_id: uuid.UUID,
    *,
    expected_sha256: str | None = None,
    limits: ExtractionLimits | None = None,
    correlation_id: str = "doc-extract",
) -> dict[str, Any]:
    """Authorize released document, verify hash, extract pages, chunk, and index into FTS."""
    lim = limits or ExtractionLimits()
    ref = doc_access.authorize_and_get_released(
        actor, source_module, source_document_id, expected_sha256=expected_sha256
    )

    with tenant_session(actor.tenant_id, engine, actor.user_id) as s:
        existing = s.execute(
            select(DocumentExtraction).where(
                DocumentExtraction.tenant_id == actor.tenant_id,
                DocumentExtraction.source_module == source_module,
                DocumentExtraction.source_document_id == source_document_id,
                DocumentExtraction.source_sha256 == ref.sha256,
            )
        ).scalar_one_or_none()
        if existing is not None and existing.active:
            chunk_count = s.execute(
                select(func.count())
                .select_from(DocumentChunk)
                .where(DocumentChunk.extraction_id == existing.id)
            ).scalar_one()
            return {
                "extraction_id": str(existing.id),
                "source_module": source_module,
                "source_document_id": str(source_document_id),
                "source_sha256": existing.source_sha256,
                "page_count": existing.page_count,
                "chunk_count": int(chunk_count),
                "reused": True,
            }

        # Invalidate any prior extractions for this source document (hash/version replaced)
        stale_ids = list(
            s.execute(
                select(DocumentExtraction.id).where(
                    DocumentExtraction.tenant_id == actor.tenant_id,
                    DocumentExtraction.source_module == source_module,
                    DocumentExtraction.source_document_id == source_document_id,
                    DocumentExtraction.source_sha256 != ref.sha256,
                )
            ).scalars()
        )
        if stale_ids:
            s.execute(delete(DocumentChunk).where(DocumentChunk.extraction_id.in_(stale_ids)))
            for sid in stale_ids:
                old = s.get(DocumentExtraction, sid)
                if old is not None:
                    old.active = False

        if ref.storage_key is not None:
            raw_bytes = objects.get(objects.released, ref.storage_key)
            actual_sha = hashlib.sha256(raw_bytes).hexdigest()
            if actual_sha != ref.sha256:
                raise Conflict("stored object SHA-256 does not match authorized metadata")
            pages = extract_pages(raw_bytes, ref.content_type, limits=lim)
        elif ref.text is not None:
            actual_sha = hashlib.sha256(ref.text.encode("utf-8")).hexdigest()
            if actual_sha != ref.sha256:
                raise Conflict("inline text SHA-256 does not match authorized metadata")
            if not ref.text.strip():
                raise ExtractionFailed("inline text is empty")
            pages = [PageText(page_no=1, text=ref.text[: lim.max_text_chars])]
        else:
            raise ExtractionFailed("authorized document has neither storage key nor inline text")

        drafts = chunk_pages(pages, limits=lim)
        if not drafts:
            raise ExtractionFailed("no chunks produced from document")

        if existing is not None:
            # Reactivate previously invalidated extraction with matching hash & rebuild chunks
            s.execute(delete(DocumentChunk).where(DocumentChunk.extraction_id == existing.id))
            existing.active = True
            existing.page_count = len(pages)
            extraction = existing
        else:
            extraction = DocumentExtraction(
                tenant_id=actor.tenant_id,
                source_module=source_module,
                source_document_id=source_document_id,
                source_sha256=ref.sha256,
                engine=ENGINE_NAME,
                engine_version=ENGINE_VERSION,
                page_count=len(pages),
                active=True,
            )
            s.add(extraction)
            s.flush()

        for d in drafts:
            s.add(
                DocumentChunk(
                    tenant_id=actor.tenant_id,
                    extraction_id=extraction.id,
                    ordinal=d.ordinal,
                    page_no=d.page_no,
                    section_label=d.section_label,
                    text=d.text,
                    tsv=func.to_tsvector("english", d.text),
                )
            )
        s.add(
            OutboxEvent(
                tenant_id=actor.tenant_id,
                type="document.extraction.completed",
                schema_version=1,
                payload={
                    "extraction_id": str(extraction.id),
                    "source_module": source_module,
                    "source_document_id": str(source_document_id),
                    "source_sha256": ref.sha256,
                    "chunk_count": len(drafts),
                },
                correlation_id=correlation_id,
            )
        )
        record_tenant_event(
            s,
            tenant_id=actor.tenant_id,
            actor_id=actor.user_id,
            action="document.extracted",
            resource_kind="document_extraction",
            resource_id=extraction.id,
            outcome="success",
            correlation_id=correlation_id,
            metadata={
                "source_module": source_module,
                "source_document_id": str(source_document_id),
                "page_count": len(pages),
                "chunk_count": len(drafts),
            },
        )
        return {
            "extraction_id": str(extraction.id),
            "source_module": source_module,
            "source_document_id": str(source_document_id),
            "source_sha256": ref.sha256,
            "page_count": len(pages),
            "chunk_count": len(drafts),
            "reused": False,
        }


def invalidate_document_in_session(
    s: Any,
    tenant_id: uuid.UUID,
    source_module: str,
    source_document_id: uuid.UUID,
    *,
    reason: str = "invalidated",
    correlation_id: str = "doc-invalidation",
) -> int:
    """Deactivate extractions and delete chunks inside an existing tenant session."""
    ext_ids = list(
        s.execute(
            select(DocumentExtraction.id).where(
                DocumentExtraction.tenant_id == tenant_id,
                DocumentExtraction.source_module == source_module,
                DocumentExtraction.source_document_id == source_document_id,
                DocumentExtraction.active.is_(True),
            )
        ).scalars()
    )
    if not ext_ids:
        return 0
    s.execute(delete(DocumentChunk).where(DocumentChunk.extraction_id.in_(ext_ids)))
    for eid in ext_ids:
        ext = s.get(DocumentExtraction, eid)
        if ext is not None:
            ext.active = False
    record_tenant_event(
        s,
        tenant_id=tenant_id,
        actor_id=None,
        action="document.invalidated",
        resource_kind=source_module,
        resource_id=source_document_id,
        outcome="success",
        correlation_id=correlation_id,
        metadata={"reason": reason, "extractions_invalidated": len(ext_ids)},
    )
    return len(ext_ids)


def invalidate_document(
    engine: Engine,
    tenant_id: uuid.UUID,
    source_module: str,
    source_document_id: uuid.UUID,
    *,
    reason: str = "invalidated",
    correlation_id: str = "doc-invalidation",
) -> int:
    """Deactivate extractions and delete chunks for an invalidated/replaced/quarantined document."""
    with tenant_session(tenant_id, engine) as s:
        return invalidate_document_in_session(
            s,
            tenant_id,
            source_module,
            source_document_id,
            reason=reason,
            correlation_id=correlation_id,
        )


def search_document_chunks(
    engine: Engine,
    doc_access: DocumentAccessPort,
    actor: ActorSnapshot,
    source_module: str,
    source_document_id: uuid.UUID,
    source_sha256: str,
    query: str | None = None,
    *,
    limit: int = 10,
    limits: ExtractionLimits | None = None,
) -> list[DocumentChunkRef]:
    """Live-authorize source document + hash, then query active PostgreSQL FTS chunks."""
    lim = limits or ExtractionLimits()
    # Mandatory live re-authorization & hash check before reading any chunks
    ref = doc_access.authorize_and_get_released(
        actor, source_module, source_document_id, expected_sha256=source_sha256
    )
    bounded_limit = max(1, min(limit, lim.max_search_results))

    with tenant_session(actor.tenant_id, engine, actor.user_id) as s:
        stmt = (
            select(DocumentChunk)
            .join(DocumentExtraction, DocumentChunk.extraction_id == DocumentExtraction.id)
            .where(
                DocumentExtraction.tenant_id == actor.tenant_id,
                DocumentExtraction.source_module == source_module,
                DocumentExtraction.source_document_id == source_document_id,
                DocumentExtraction.source_sha256 == ref.sha256,
                DocumentExtraction.active.is_(True),
            )
        )
        if query and query.strip():
            clean_q = query.strip()[: lim.max_query_chars]
            tsq = func.plainto_tsquery("english", clean_q)
            stmt = stmt.where(DocumentChunk.tsv.op("@@")(tsq)).order_by(
                func.ts_rank(DocumentChunk.tsv, tsq).desc(),
                DocumentChunk.ordinal.asc(),
            )
        else:
            stmt = stmt.order_by(DocumentChunk.ordinal.asc())

        rows = s.execute(stmt.limit(bounded_limit)).scalars().all()
        return [
            DocumentChunkRef(
                chunk_id=r.id,
                source_document_id=source_document_id,
                source_sha256=ref.sha256,
                page_no=r.page_no,
                section_label=r.section_label,
                text=r.text,
            )
            for r in rows
        ]


class DocumentsRetrievalAdapter(DocumentRetrievalPort):
    """Concrete `DocumentRetrievalPort` backed by PostgreSQL FTS and live `DocumentAccessPort`."""

    def __init__(self, engine: Engine, doc_access: DocumentAccessPort) -> None:
        self._engine = engine
        self._doc_access = doc_access

    def search_chunks(
        self,
        actor: ActorSnapshot,
        source_module: str,
        source_document_id: uuid.UUID,
        source_sha256: str,
        query: str | None = None,
        *,
        limit: int = 10,
    ) -> list[DocumentChunkRef]:
        return search_document_chunks(
            self._engine,
            self._doc_access,
            actor,
            source_module,
            source_document_id,
            source_sha256,
            query=query,
            limit=limit,
        )
