"""Read-only `DocumentAccessPort` adapter for Vendor documents (no business logic changes)."""

from __future__ import annotations

import uuid

from sqlalchemy.engine import Engine

from trust.modules.vendors.models import Vendor, VendorDocument
from trust.shared.ai_ports import ActorSnapshot, ReleasedDocumentRef
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound
from trust.shared.storage import tenant_key


class DocumentNotReleased(Conflict):
    code = "DOCUMENT_NOT_RELEASED"
    title = "Document not released"


def authorize_and_get_vendor_document(
    engine: Engine,
    actor: ActorSnapshot,
    source_document_id: uuid.UUID,
    *,
    expected_sha256: str | None = None,
    expected_subject_id: uuid.UUID | None = None,
) -> ReleasedDocumentRef:
    if "vendor.read" not in actor.permissions:
        raise Forbidden("missing permission", required="vendor.read")
    with tenant_session(actor.tenant_id, engine, actor.user_id) as s:
        doc = s.get(VendorDocument, source_document_id)
        if doc is None:
            raise NotFound("vendor document not found")
        vendor = s.get(Vendor, doc.vendor_id)
        if vendor is None:
            raise NotFound("vendor not found")
        if expected_subject_id is not None and doc.vendor_id != expected_subject_id:
            raise Forbidden("document does not belong to the target vendor")
        if actor.user_kind == "external" and actor.vendor_id != vendor.id:
            raise Forbidden("external account cannot access another vendor's document")
        if doc.status != "released":
            raise DocumentNotReleased(f"document is not released (status='{doc.status}')")
        if expected_sha256 is not None and doc.sha256 != expected_sha256:
            raise Conflict("document source hash mismatch (stale version)")
        return ReleasedDocumentRef(
            source_module="vendors",
            source_document_id=doc.id,
            sha256=doc.sha256,
            classification="internal",
            title=doc.filename,
            content_type=doc.content_type,
            storage_key=tenant_key(actor.tenant_id, str(doc.id)),
            size_bytes=doc.size_bytes,
            subject_id=doc.vendor_id,
        )
