"""Document access adapter for the Document Library module.

Implements `DocumentAccessPort` so the extraction worker can authorize and
verify library documents without importing library service internals into the
worker runner. Follows the same engine-based session pattern as
`vendors.doc_access.authorize_and_get_vendor_document`.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.engine import Engine

from trust.modules.documents.models import LibraryDocument, LibraryVersion
from trust.shared.ai_ports import ActorSnapshot, DocumentAccessPort, ReleasedDocumentRef
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, NotFound, ValidationFailed


class LibraryDocumentAccessPort(DocumentAccessPort):
    """Authorize and retrieve released library documents for extraction/indexing.

    Every call opens its own tenant-scoped session. The actor's tenant_id is
    enforced by RLS; the adapter additionally checks ownership/admin permission.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def authorize_and_get_released(
        self,
        actor: ActorSnapshot,
        source_module: str,
        source_document_id: uuid.UUID,
        *,
        expected_sha256: str | None = None,
        expected_subject_id: uuid.UUID | None = None,
    ) -> ReleasedDocumentRef:
        if source_module != "documents":
            raise ValidationFailed(
                f"unsupported document source module '{source_module}'"
            )

        with tenant_session(actor.tenant_id, self._engine, actor.user_id) as s:
            doc = s.get(LibraryDocument, source_document_id)
            if doc is None:
                raise NotFound("library document not found")

            # Only the owner or a tenant admin can trigger extraction.
            if doc.owner_id != actor.user_id and "tenant.admin" not in actor.permissions:
                raise Forbidden("only the document owner can extract")

            # Extraction is only meaningful for active (non-trashed) documents.
            if doc.status != "active":
                raise ValidationFailed(
                    f"document is not active (status='{doc.status}')"
                )

            # Get the latest released version's storage metadata.
            version = s.execute(
                select(LibraryVersion)
                .where(LibraryVersion.document_id == doc.id)
                .order_by(LibraryVersion.version_no.desc())
                .limit(1)
            ).scalar_one_or_none()
            if version is None:
                raise NotFound("no released version found for document")

            if expected_sha256 is not None and version.sha256 != expected_sha256:
                raise ValidationFailed(
                    "document SHA-256 mismatch; content may have changed"
                )

            if expected_subject_id is not None and doc.owner_id != expected_subject_id:
                raise Forbidden("document does not belong to the expected subject")

            return ReleasedDocumentRef(
                source_module="documents",
                source_document_id=doc.id,
                sha256=version.sha256,
                classification="internal",
                title=doc.name,
                content_type=version.content_type,
                storage_key=version.storage_key,
                size_bytes=version.size_bytes,
                subject_id=doc.owner_id,
            )
