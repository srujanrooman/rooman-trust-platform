"""Shared leaf ports and DTOs for Trust AI and Documents (dependency inversion; no module imports)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ActorSnapshot:
    """Minimal caller identity passed across module boundaries without importing platform.authorization."""

    user_id: uuid.UUID
    tenant_id: uuid.UUID
    kind: str  # "human" | "service" | "ai"
    user_kind: str  # "internal" | "external"
    vendor_id: uuid.UUID | None
    permissions: frozenset[str]


@dataclass(frozen=True)
class ReleasedDocumentRef:
    source_module: str
    source_document_id: uuid.UUID
    sha256: str
    classification: str  # "public" | "internal" | "confidential" | "restricted"
    title: str
    content_type: str
    text: str | None = None
    storage_key: str | None = None
    size_bytes: int | None = None
    subject_id: uuid.UUID | None = None


@dataclass(frozen=True)
class DocumentChunkRef:
    chunk_id: uuid.UUID
    source_document_id: uuid.UUID
    source_sha256: str
    page_no: int
    section_label: str | None
    text: str


class DocumentAccessPort(Protocol):
    """Implemented by owning modules (vendors, contracts, forms) to authorize and verify live released docs."""

    def authorize_and_get_released(
        self,
        actor: ActorSnapshot,
        source_module: str,
        source_document_id: uuid.UUID,
        *,
        expected_sha256: str | None = None,
        expected_subject_id: uuid.UUID | None = None,
    ) -> ReleasedDocumentRef: ...


class DocumentRetrievalPort(Protocol):
    """Implemented by trust.modules.documents for ACL-enforced FTS chunk retrieval."""

    def search_chunks(
        self,
        actor: ActorSnapshot,
        source_module: str,
        source_document_id: uuid.UUID,
        source_sha256: str,
        query: str | None = None,
        *,
        limit: int = 10,
    ) -> list[DocumentChunkRef]: ...


class SubjectAccessPort(Protocol):
    """Implemented by owning modules to authorize subject access and return safe non-secret context."""

    def authorize_subject(
        self,
        actor: ActorSnapshot,
        subject_module: str,
        subject_id: uuid.UUID,
        *,
        task_key: str | None = None,
    ) -> dict[str, Any]: ...


class ApplyResultPort(Protocol):
    """Implemented by target modules to apply an accepted AI result inside the caller's DB transaction.

    Implementations MUST use the supplied `session` and MUST NOT commit or open an independent transaction.
    Returns `True` only when a target business record was actually updated.
    """

    def apply(
        self,
        session: Any,
        actor: ActorSnapshot,
        *,
        task_key: str,
        subject_kind: str,
        subject_id: uuid.UUID,
        source_document_ids: tuple[uuid.UUID, ...],
        payload: dict[str, Any],
    ) -> bool: ...
