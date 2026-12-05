"""Read-only `DocumentAccessPort` adapter for Contract version documents (no business logic changes)."""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import select
from sqlalchemy.engine import Engine

from trust.modules.contracts.catalogue import VENDOR_VISIBLE_STATUSES
from trust.modules.contracts.models import Contract, ContractVersion
from trust.shared.ai_ports import ActorSnapshot, ReleasedDocumentRef
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound
from trust.shared.storage import tenant_key


class DocumentNotReleased(Conflict):
    code = "DOCUMENT_NOT_RELEASED"
    title = "Document not released"


def authorize_and_get_contract_document(
    engine: Engine,
    actor: ActorSnapshot,
    source_document_id: uuid.UUID,
    *,
    expected_sha256: str | None = None,
    expected_subject_id: uuid.UUID | None = None,
) -> ReleasedDocumentRef:
    if "contract.read" not in actor.permissions:
        raise Forbidden("missing permission", required="contract.read")
    with tenant_session(actor.tenant_id, engine, actor.user_id) as s:
        cv = s.execute(
            select(ContractVersion).where(ContractVersion.document_id == source_document_id)
        ).scalar_one_or_none()
        if cv is None:
            cv = s.get(ContractVersion, source_document_id)
        if cv is None:
            raise NotFound("contract document not found")
        contract = s.get(Contract, cv.contract_id)
        if contract is None:
            raise NotFound("contract not found")
        if expected_subject_id is not None and contract.id != expected_subject_id:
            raise Forbidden("document does not belong to the target contract")
        if actor.user_kind == "external" and (
            actor.vendor_id != contract.vendor_id or contract.status not in VENDOR_VISIBLE_STATUSES
        ):
            raise Forbidden("external account cannot access this contract")
        if cv.document_id is not None:
            if cv.document_status != "released":
                raise DocumentNotReleased(
                    f"contract document is not released (status='{cv.document_status}')"
                )
            sha = cv.document_sha256 or ""
            if expected_sha256 is not None and sha != expected_sha256:
                raise Conflict("contract document hash mismatch (stale version)")
            return ReleasedDocumentRef(
                source_module="contracts",
                source_document_id=source_document_id,
                sha256=sha,
                classification="confidential",
                title=cv.document_filename or contract.title,
                content_type=cv.document_content_type or "application/pdf",
                storage_key=tenant_key(actor.tenant_id, f"contract-{cv.document_id}"),
                size_bytes=cv.document_size_bytes,
                subject_id=contract.id,
            )
        # Fallback to inline contract body_text when no binary attachment is attached
        sha = hashlib.sha256(cv.body_text.encode("utf-8")).hexdigest()
        if expected_sha256 is not None and sha != expected_sha256:
            raise Conflict("contract text hash mismatch (stale version)")
        return ReleasedDocumentRef(
            source_module="contracts",
            source_document_id=cv.id,
            sha256=sha,
            classification="confidential",
            title=contract.title,
            content_type="text/plain",
            text=cv.body_text,
            size_bytes=len(cv.body_text.encode("utf-8")),
            subject_id=contract.id,
        )
