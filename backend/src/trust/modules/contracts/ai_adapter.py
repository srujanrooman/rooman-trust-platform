"""Contract subject authorization, baseline snapshot, and ApplyPort adapter for Trust AI."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from trust.modules.contracts.catalogue import EDITABLE_STATUSES
from trust.modules.contracts.models import (
    ClauseLibraryItem,
    Contract,
    ContractClause,
    ContractTemplate,
    ContractVersion,
)
from trust.platform.audit.service import record_tenant_event
from trust.shared.ai_ports import ActorSnapshot
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

CONTRACT_APPLY_ALLOWLIST = frozenset({"contract_clause_identification"})


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def authorize_and_summarize_contract(
    engine: Engine,
    actor: ActorSnapshot,
    contract_id: uuid.UUID,
) -> dict[str, Any]:
    """Authorize caller for `contract_id` and return safe context plus approved baselines."""
    if "contract.read" not in actor.permissions:
        raise Forbidden("missing permission", required="contract.read")
    if actor.user_kind == "external":
        raise Forbidden("external accounts cannot access Contracts AI")

    with tenant_session(actor.tenant_id, engine, actor.user_id) as s:
        c = s.get(Contract, contract_id)
        if c is None:
            raise NotFound("contract not found")

        cv: ContractVersion | None = None
        if c.current_version_id is not None:
            cv = s.get(ContractVersion, c.current_version_id)
            if cv is None or cv.contract_id != c.id:
                raise NotFound("current contract version not found")

        clauses: list[dict[str, Any]] = []
        if cv is not None:
            rows = (
                s.execute(
                    select(ContractClause)
                    .where(ContractClause.contract_version_id == cv.id)
                    .order_by(ContractClause.created_at)
                )
                .scalars()
                .all()
            )
            clauses = [
                {
                    "id": str(cl.id),
                    "clause_type": cl.clause_type,
                    "title": cl.title,
                    "source": cl.source,
                    "status": cl.status,
                }
                for cl in rows
            ]

        baseline_refs: list[dict[str, Any]] = []
        if c.template_id is not None:
            tpl = s.get(ContractTemplate, c.template_id)
            if tpl is not None and tpl.status == "approved":
                baseline_refs.append(
                    {
                        "kind": "template",
                        "id": str(tpl.id),
                        "name": tpl.name,
                        "contract_type": tpl.contract_type,
                        "version_no": tpl.version_no,
                        "status": tpl.status,
                        "body_sha256": _sha256_text(tpl.body_template),
                        "body": tpl.body_template,
                    }
                )

        approved_clauses = (
            s.execute(
                select(ClauseLibraryItem)
                .where(ClauseLibraryItem.status == "approved")
                .order_by(ClauseLibraryItem.key, ClauseLibraryItem.version_no)
            )
            .scalars()
            .all()
        )
        for item in approved_clauses:
            baseline_refs.append(
                {
                    "kind": "clause_library",
                    "id": str(item.id),
                    "key": item.key,
                    "title": item.title,
                    "category": item.category,
                    "version_no": item.version_no,
                    "status": item.status,
                    "body_sha256": _sha256_text(item.body),
                    "body": item.body,
                }
            )

        return {
            "contract_id": str(c.id),
            "title": c.title,
            "contract_type": c.contract_type,
            "status": c.status,
            "relationship_kind": c.relationship_kind,
            "current_version_id": str(cv.id) if cv is not None else None,
            "current_version_no": c.current_version_no,
            "current_version_frozen": cv.frozen if cv is not None else None,
            "current_version_document_id": (
                str(cv.document_id) if cv is not None and cv.document_id is not None else None
            ),
            "current_version_document_status": cv.document_status if cv is not None else None,
            "current_version_document_sha256": cv.document_sha256 if cv is not None else None,
            "clauses": clauses,
            "baseline_refs": baseline_refs,
        }


def apply_contract_ai_result(
    session: Any,
    actor: ActorSnapshot,
    *,
    task_key: str,
    subject_kind: str,
    subject_id: uuid.UUID,
    source_document_ids: tuple[uuid.UUID, ...],
    payload: dict[str, Any],
) -> bool:
    """Apply a human-reviewed AI clause suggestion to an editable ContractVersion.

    Strictly restricted to `CONTRACT_APPLY_ALLOWLIST`. Never modifies contract status,
    approvals, signatures, or obligations, and never commits the caller's transaction.
    """
    if task_key not in CONTRACT_APPLY_ALLOWLIST:
        raise Forbidden(f"task '{task_key}' is not authorized to apply changes to contract records")
    if "contract.edit" not in actor.permissions:
        raise Forbidden("missing permission", required="contract.edit")
    if actor.user_kind == "external":
        raise Forbidden("external accounts cannot apply Contracts AI updates")
    if subject_kind != "contract":
        raise Forbidden("invalid subject_kind for contract apply adapter")

    c = session.get(Contract, subject_id)
    if c is None:
        raise NotFound("contract not found")
    if c.status not in EDITABLE_STATUSES:
        raise Conflict(f"contract status '{c.status}' is not editable")
    if c.current_version_id is None:
        raise Conflict("contract has no current version")

    cv = session.get(ContractVersion, c.current_version_id)
    if cv is None or cv.contract_id != c.id:
        raise NotFound("current contract version not found")
    if cv.frozen:
        raise Conflict("frozen contract version cannot be modified")

    if source_document_ids:
        if cv.document_id is not None:
            if cv.document_status != "released":
                raise Conflict(
                    f"contract source document is not released (status='{cv.document_status}')"
                )
            if any(doc_id != cv.document_id for doc_id in source_document_ids):
                raise Conflict(
                    "source document does not match the current contract version document"
                )
        elif any(doc_id != cv.id for doc_id in source_document_ids):
            raise Conflict("source document does not match the current contract version")

    clause_type_raw = payload.get("clause_type")
    title_raw = payload.get("title")
    body_raw = payload.get("body")
    if (
        not isinstance(clause_type_raw, str)
        or not clause_type_raw.strip()
        or not isinstance(title_raw, str)
        or not title_raw.strip()
        or not isinstance(body_raw, str)
        or not body_raw.strip()
    ):
        raise ValidationFailed(
            "clause_type, title, and body are required to apply a contract clause"
        )

    clause_type = clause_type_raw.strip().lower()
    title = title_raw.strip()
    body = body_raw.strip()
    if len(clause_type) > 60:
        raise ValidationFailed("clause_type exceeds maximum length of 60 characters")
    if len(title) > 200:
        raise ValidationFailed("title exceeds maximum length of 200 characters")

    existing = session.execute(
        select(ContractClause).where(
            ContractClause.contract_version_id == cv.id,
            ContractClause.clause_type == clause_type,
            ContractClause.title == title,
            ContractClause.body == body,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise Conflict("an identical clause already exists on the current contract version")

    cl = ContractClause(
        tenant_id=actor.tenant_id,
        contract_version_id=cv.id,
        clause_type=clause_type,
        title=title,
        body=body,
        source="ai_suggestion_accepted",
        status="accepted",
        created_by=actor.user_id,
    )
    session.add(cl)
    session.flush()
    record_tenant_event(
        session,
        tenant_id=actor.tenant_id,
        actor_id=actor.user_id,
        action="contract.clause_added_from_ai",
        resource_kind="contract_clause",
        resource_id=cl.id,
        outcome="success",
        correlation_id=f"ai-apply-{cl.id}",
        metadata={
            "contract_id": str(c.id),
            "contract_version_id": str(cv.id),
            "clause_type": clause_type,
            "task_key": task_key,
        },
    )
    return True
