"""Multi-module `DocumentAccessPort` dispatcher (enforces Vault exclusion and module ownership)."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from trust.shared.ai_ports import ActorSnapshot, DocumentAccessPort, ReleasedDocumentRef
from trust.shared.errors import Forbidden, ValidationFailed

ModuleAccessFn = Callable[[ActorSnapshot, uuid.UUID, str | None], ReleasedDocumentRef]


class MultiModuleDocumentAccessPort(DocumentAccessPort):
    """Routes live authorization and metadata checks to the owning module without cross-imports."""

    def __init__(self, handlers: dict[str, ModuleAccessFn] | None = None) -> None:
        self._handlers: dict[str, ModuleAccessFn] = dict(handlers or {})

    def register(self, source_module: str, fn: ModuleAccessFn) -> None:
        if source_module == "vault":
            raise Forbidden("Vault is strictly excluded from Documents and AI")
        self._handlers[source_module] = fn

    def authorize_and_get_released(
        self,
        actor: ActorSnapshot,
        source_module: str,
        source_document_id: uuid.UUID,
        *,
        expected_sha256: str | None = None,
        expected_subject_id: uuid.UUID | None = None,
    ) -> ReleasedDocumentRef:
        if source_module == "vault":
            raise Forbidden("Vault is strictly excluded from Documents and AI")
        handler = self._handlers.get(source_module)
        if handler is None:
            raise ValidationFailed(f"unsupported document source module '{source_module}'")
        ref = handler(actor, source_document_id, expected_sha256)
        if (
            expected_subject_id is not None
            and ref.subject_id is not None
            and ref.subject_id != expected_subject_id
        ):
            raise Forbidden("document does not belong to the target subject")
        return ref
