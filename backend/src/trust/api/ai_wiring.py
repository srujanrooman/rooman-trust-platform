"""Composition-layer wiring for Trust AI Gateway across independent business modules."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.engine import Engine

from trust.modules.contracts.ai_adapter import (
    apply_contract_ai_result,
    authorize_and_summarize_contract,
)
from trust.modules.contracts.doc_access import authorize_and_get_contract_document
from trust.modules.documents.access import MultiModuleDocumentAccessPort
from trust.modules.documents.service import DocumentsRetrievalAdapter
from trust.modules.forms.ai_adapter import (
    apply_form_ai_result,
    authorize_and_summarize_submission,
)
from trust.modules.forms.doc_access import authorize_and_get_form_attachment
from trust.modules.trust_ai.gateway import AIGateway
from trust.modules.vendors.ai_adapter import (
    apply_vendor_ai_result,
    authorize_and_summarize_vendor,
)
from trust.modules.vendors.doc_access import authorize_and_get_vendor_document
from trust.shared.ai_ports import ActorSnapshot, ApplyResultPort, SubjectAccessPort
from trust.shared.errors import ValidationFailed


class _SubjectRouter(SubjectAccessPort):
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def authorize_subject(
        self,
        actor: ActorSnapshot,
        subject_module: str,
        subject_id: uuid.UUID,
        *,
        task_key: str | None = None,
    ) -> dict[str, Any]:
        if subject_module == "vendors":
            return authorize_and_summarize_vendor(self._engine, actor, subject_id)
        if subject_module == "contracts":
            return authorize_and_summarize_contract(self._engine, actor, subject_id)
        if subject_module == "forms":
            return authorize_and_summarize_submission(
                self._engine, actor, subject_id, task_key=task_key
            )
        raise ValidationFailed(f"subject authorization not configured for '{subject_module}'")


class _ApplyRouter(ApplyResultPort):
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
    ) -> bool:
        if subject_kind == "vendor":
            return apply_vendor_ai_result(
                session,
                actor,
                task_key=task_key,
                subject_kind=subject_kind,
                subject_id=subject_id,
                source_document_ids=source_document_ids,
                payload=payload,
            )
        if subject_kind == "contract":
            return apply_contract_ai_result(
                session,
                actor,
                task_key=task_key,
                subject_kind=subject_kind,
                subject_id=subject_id,
                source_document_ids=source_document_ids,
                payload=payload,
            )
        if subject_kind == "form_submission":
            return apply_form_ai_result(
                session,
                actor,
                task_key=task_key,
                subject_kind=subject_kind,
                subject_id=subject_id,
                source_document_ids=source_document_ids,
                payload=payload,
            )
        raise ValidationFailed(f"apply handler not configured for '{subject_kind}'")


def build_ai_gateway(engine: Engine) -> AIGateway:
    doc_access = MultiModuleDocumentAccessPort(
        {
            "vendors": lambda a, did, exp: authorize_and_get_vendor_document(
                engine, a, did, expected_sha256=exp
            ),
            "contracts": lambda a, did, exp: authorize_and_get_contract_document(
                engine, a, did, expected_sha256=exp
            ),
            "forms": lambda a, did, exp: authorize_and_get_form_attachment(
                engine, a, did, expected_sha256=exp
            ),
        }
    )
    doc_retrieval = DocumentsRetrievalAdapter(engine, doc_access)
    return AIGateway(
        doc_access=doc_access,
        subject_access=_SubjectRouter(engine),
        doc_retrieval=doc_retrieval,
        apply_port=_ApplyRouter(),
    )
