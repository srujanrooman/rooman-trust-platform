"""Contracts core use-cases: creation, immutable versions, diffs, review, approvals, AI review."""

from __future__ import annotations

import difflib
import hashlib
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from trust.modules.contracts import analysis
from trust.modules.contracts._common import (
    InvalidTransition,
    audit_event,
    caller_roles,
    check_perm,
    emit_event,
    is_external,
    now_utc,
    render_template,
    scope_contract,
)
from trust.modules.contracts.catalogue import (
    ACTION_PERMISSION,
    CONTRACT_TYPES,
    EDITABLE_STATUSES,
    REASON_REQUIRED,
    RELATIONSHIP_KINDS,
    TRANSITIONS,
    default_stages_for_value,
)
from trust.modules.contracts.documents import (
    DOCX_MIME,
    extract_docx_text,
    validate_contract_upload,
)
from trust.modules.contracts.models import (
    ClauseLibraryItem,
    Contract,
    ContractAiSuggestion,
    ContractApproval,
    ContractClause,
    ContractComment,
    ContractObligation,
    ContractParty,
    ContractTemplate,
    ContractVersion,
    SignatureRequest,
    VendorEligibilityCache,
)
from trust.platform.authorization.catalogue import ROLES
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.mailer import Email
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.files import SignatureScanner, extract_text, safe_filename, scanner_for
from trust.shared.storage import tenant_key

SCANNER = SignatureScanner()
ANALYZER: analysis.ContractAnalyzer = analysis.RuleBasedContractAnalyzer()


# ------------------------------------------------------------------ views


def _contract_view(c: Contract, *, external: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(c.id),
        "vendor_id": str(c.vendor_id),
        "title": c.title,
        "contract_type": c.contract_type,
        "relationship_kind": c.relationship_kind,
        "parent_contract_id": str(c.parent_contract_id) if c.parent_contract_id else None,
        "status": c.status,
        "value_amount": str(c.value_amount) if c.value_amount is not None else None,
        "value_currency": c.value_currency,
        "start_on": c.start_on.isoformat() if c.start_on else None,
        "end_on": c.end_on.isoformat() if c.end_on else None,
        "renewal_on": c.renewal_on.isoformat() if c.renewal_on else None,
        "notice_days": c.notice_days,
        "current_version_id": str(c.current_version_id) if c.current_version_id else None,
        "current_version_no": c.current_version_no,
        "created_at": c.created_at.isoformat(),
    }
    if not external:
        out["template_id"] = str(c.template_id) if c.template_id else None
        out["owner_id"] = str(c.owner_id)
        out["vendor_status_flag"] = c.vendor_status_flag
        out["status_reason"] = c.status_reason
    return out


def _version_view(v: ContractVersion) -> dict[str, Any]:
    return {
        "id": str(v.id),
        "contract_id": str(v.contract_id),
        "version_no": v.version_no,
        "body_text": v.body_text,
        "summary": v.summary,
        "document_id": str(v.document_id) if v.document_id else None,
        "document_filename": v.document_filename,
        "document_status": v.document_status,
        "scan_result": v.scan_result,
        "analysis_status": v.analysis_status,
        "frozen": v.frozen,
        "created_by": str(v.created_by),
        "created_at": v.created_at.isoformat(),
    }


def _clause_view(cl: ContractClause) -> dict[str, Any]:
    return {
        "id": str(cl.id),
        "clause_type": cl.clause_type,
        "title": cl.title,
        "body": cl.body,
        "source": cl.source,
        "status": cl.status,
        "created_at": cl.created_at.isoformat(),
    }


def _comment_view(cm: ContractComment) -> dict[str, Any]:
    return {
        "id": str(cm.id),
        "contract_version_id": str(cm.contract_version_id),
        "author_id": str(cm.author_id),
        "body": cm.body,
        "resolved": cm.resolved,
        "resolved_at": cm.resolved_at.isoformat() if cm.resolved_at else None,
        "created_at": cm.created_at.isoformat(),
    }


def _approval_view(a: ContractApproval) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "stage_no": a.stage_no,
        "stage_name": a.stage_name,
        "required_role": a.required_role,
        "status": a.status,
        "approver_id": str(a.approver_id) if a.approver_id else None,
        "comment": a.comment,
        "decided_at": a.decided_at.isoformat() if a.decided_at else None,
    }


def _suggestion_view(a: ContractAiSuggestion) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "contract_version_id": str(a.contract_version_id),
        "kind": a.kind,
        "clause_type": a.clause_type,
        "value": a.value,
        "severity": a.severity,
        "confidence": a.confidence,
        "evidence": a.evidence,
        "method": a.method,
        "status": a.status,
    }


def _run_analysis(
    s: Session,
    c: Contract,
    v: ContractVersion,
    text: str | None = None,
) -> None:
    target = text if text is not None else v.body_text
    try:
        suggestions = ANALYZER.analyze(
            target, c.contract_type, c.start_on, c.end_on, c.value_amount
        )
        v.analysis_status = "manual_required" if target is None else "done"
    except Exception:  # noqa: BLE001 - analysis failure must not block authoring
        suggestions, v.analysis_status = [], "failed"
    for item in suggestions:
        s.add(
            ContractAiSuggestion(
                tenant_id=c.tenant_id,
                contract_id=c.id,
                contract_version_id=v.id,
                kind=item.kind,
                clause_type=item.clause_type,
                value=item.value,
                severity=item.severity,
                confidence=item.confidence,
                evidence=item.evidence,
                method=analysis.METHOD,
            )
        )


def _ensure_vendor_active(s: Session, vendor_id: uuid.UUID) -> None:
    elig = s.execute(
        select(VendorEligibilityCache).where(VendorEligibilityCache.vendor_id == vendor_id)
    ).scalar_one_or_none()
    if elig is None or elig.vendor_status != "active":
        raise ValidationFailed(
            "vendor must be active before creating or advancing a contract",
            code="VENDOR_NOT_ACTIVE",
        )


# --------------------------------------------------------------- eligible vendors


def list_eligible_vendors(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.execute(
            select(VendorEligibilityCache)
            .where(VendorEligibilityCache.vendor_status == "active")
            .order_by(VendorEligibilityCache.updated_at.desc())
        ).scalars()
        return [
            {
                "vendor_id": str(r.vendor_id),
                "vendor_status": r.vendor_status,
                "updated_at": r.updated_at.isoformat(),
            }
            for r in rows
        ]


# --------------------------------------------------------------- contracts


@dataclass(frozen=True)
class PartyInput:
    party_kind: str
    name: str
    email: str | None = None
    role_label: str | None = None
    vendor_id: uuid.UUID | None = None


@dataclass(frozen=True)
class ContractCreateInput:
    vendor_id: uuid.UUID
    title: str
    contract_type: str
    template_id: uuid.UUID | None = None
    parent_contract_id: uuid.UUID | None = None
    relationship_kind: str = "original"
    value_amount: Decimal | None = None
    value_currency: str | None = None
    start_on: date | None = None
    end_on: date | None = None
    renewal_on: date | None = None
    notice_days: int | None = None
    body_text: str | None = None
    summary: str | None = None
    parties: tuple[PartyInput, ...] = ()
    clause_library_item_ids: tuple[uuid.UUID, ...] = ()


def create_contract(
    ctx: PlatformContext, p: Principal, data: ContractCreateInput
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.create")
    if data.contract_type not in CONTRACT_TYPES:
        raise ValidationFailed(f"contract_type must be one of: {', '.join(sorted(CONTRACT_TYPES))}")
    if data.relationship_kind not in RELATIONSHIP_KINDS:
        raise ValidationFailed("relationship_kind must be original, amendment or renewal")
    if data.start_on and data.end_on and data.end_on < data.start_on:
        raise ValidationFailed("end_on must be on or after start_on")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _ensure_vendor_active(s, data.vendor_id)
        if data.parent_contract_id is not None:
            parent = s.get(Contract, data.parent_contract_id)
            if parent is None:
                raise NotFound("parent contract not found")
            if parent.vendor_id != data.vendor_id:
                raise ValidationFailed("linked contract must belong to the same vendor")
            if data.relationship_kind == "original":
                raise ValidationFailed(
                    "relationship_kind must be amendment or renewal when parent_contract_id is set"
                )
        elif data.relationship_kind != "original":
            raise ValidationFailed("parent_contract_id is required for amendments and renewals")

        body_text = (data.body_text or "").strip()
        if data.template_id is not None:
            tmpl = s.get(ContractTemplate, data.template_id)
            if tmpl is None:
                raise NotFound("template not found")
            if tmpl.status != "approved":
                raise ValidationFailed(
                    "only approved templates can be used to generate contracts",
                    code="TEMPLATE_NOT_APPROVED",
                )
            if not body_text:
                body_text = render_template(
                    tmpl.body_template,
                    {
                        "title": data.title.strip(),
                        "vendor_id": str(data.vendor_id),
                        "contract_type": data.contract_type,
                        "start_on": data.start_on.isoformat() if data.start_on else "",
                        "end_on": data.end_on.isoformat() if data.end_on else "",
                        "value_amount": str(data.value_amount) if data.value_amount else "",
                        "value_currency": data.value_currency or "",
                    },
                )
        if not body_text:
            raise ValidationFailed("body_text or an approved template_id is required")

        c = Contract(
            tenant_id=p.tenant_id,
            vendor_id=data.vendor_id,
            title=data.title.strip(),
            contract_type=data.contract_type,
            template_id=data.template_id,
            parent_contract_id=data.parent_contract_id,
            relationship_kind=data.relationship_kind,
            owner_id=p.user_id,
            value_amount=data.value_amount,
            value_currency=data.value_currency.upper() if data.value_currency else None,
            start_on=data.start_on,
            end_on=data.end_on,
            renewal_on=data.renewal_on,
            notice_days=data.notice_days,
            created_by=p.user_id,
        )
        s.add(c)
        s.flush()

        v1 = ContractVersion(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            version_no=1,
            body_text=body_text,
            summary=data.summary.strip() if data.summary else "Initial draft",
            created_by=p.user_id,
        )
        s.add(v1)
        s.flush()
        c.current_version_id = v1.id
        c.current_version_no = 1

        for party in data.parties:
            if party.party_kind not in ("organization", "vendor", "external_signatory"):
                raise ValidationFailed("invalid party_kind")
            s.add(
                ContractParty(
                    tenant_id=p.tenant_id,
                    contract_id=c.id,
                    party_kind=party.party_kind,
                    name=party.name.strip(),
                    email=party.email.strip().lower() if party.email else None,
                    role_label=party.role_label,
                    vendor_id=party.vendor_id,
                )
            )

        for cid in data.clause_library_item_ids:
            lib = s.get(ClauseLibraryItem, cid)
            if lib is None or lib.status != "approved":
                raise ValidationFailed("attached clause library item must exist and be approved")
            s.add(
                ContractClause(
                    tenant_id=p.tenant_id,
                    contract_version_id=v1.id,
                    clause_library_item_id=lib.id,
                    clause_type=lib.category,
                    title=lib.title,
                    body=lib.body,
                    source="template",
                    created_by=p.user_id,
                )
            )

        _run_analysis(s, c, v1)
        audit_event(
            s,
            p,
            "contract.created",
            "contract",
            c.id,
            {"vendor_id": str(c.vendor_id), "relationship_kind": c.relationship_kind},
        )
        emit_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "contract.created",
            {"contract_id": str(c.id), "vendor_id": str(c.vendor_id)},
        )
        return _contract_view(c)


DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100
CONTRACT_SORT_COLUMNS = {
    "created_at": Contract.created_at,
    "updated_at": Contract.updated_at,
    "title": Contract.title,
    "status": Contract.status,
    "end_on": Contract.end_on,
    "value_amount": Contract.value_amount,
}


def list_contracts(
    ctx: PlatformContext,
    p: Principal,
    *,
    status: str | None = None,
    vendor_id: uuid.UUID | None = None,
    contract_type: str | None = None,
    q: str | None = None,
    expiring_within_days: int | None = None,
    vendor_status_flag: str | None = None,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
    sort: str = "created_at",
    order: str = "desc",
) -> dict[str, Any]:
    """One page of contracts plus the total number of matches.

    ``limit`` is clamped to 1..MAX_PAGE_SIZE and ``offset`` to >= 0. ``sort`` must be one of
    ``CONTRACT_SORT_COLUMNS``; ``id`` is always the final tie-breaker so pages are stable.
    """
    check_perm(ctx, p, "contract.read")
    ext = is_external(p)
    if sort not in CONTRACT_SORT_COLUMNS:
        raise ValidationFailed(f"sort must be one of: {', '.join(sorted(CONTRACT_SORT_COLUMNS))}")
    if order not in ("asc", "desc"):
        raise ValidationFailed("order must be 'asc' or 'desc'")
    limit = max(1, min(limit, MAX_PAGE_SIZE))
    offset = max(0, offset)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(Contract)
        if ext:
            from trust.modules.contracts.catalogue import VENDOR_VISIBLE_STATUSES

            stmt = stmt.where(
                Contract.vendor_id == p.vendor_id,
                Contract.status.in_(VENDOR_VISIBLE_STATUSES),
            )
        if status:
            stmt = stmt.where(Contract.status == status)
        if vendor_id and not ext:
            stmt = stmt.where(Contract.vendor_id == vendor_id)
        if contract_type:
            stmt = stmt.where(Contract.contract_type == contract_type)
        if vendor_status_flag and not ext:
            stmt = stmt.where(Contract.vendor_status_flag == vendor_status_flag)
        if q and q.strip():
            stmt = stmt.where(Contract.title.ilike(f"%{q.strip()}%"))
        if expiring_within_days is not None:
            horizon = date.today() + timedelta(days=expiring_within_days)
            stmt = stmt.where(
                Contract.end_on.is_not(None),
                Contract.end_on <= horizon,
                Contract.status.in_(("executed", "renewing")),
            )
        total = s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        sort_col = CONTRACT_SORT_COLUMNS[sort]
        direction = sort_col.asc() if order == "asc" else sort_col.desc()
        page = stmt.order_by(direction.nulls_last(), Contract.id.asc()).limit(limit).offset(offset)
        return {
            "items": [_contract_view(c, external=ext) for c in s.execute(page).scalars()],
            "total": int(total),
            "limit": limit,
            "offset": offset,
        }


def get_contract(ctx: PlatformContext, p: Principal, contract_id: uuid.UUID) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    ext = is_external(p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        out = _contract_view(c, external=ext)
        parties = s.execute(
            select(ContractParty).where(ContractParty.contract_id == c.id)
        ).scalars()
        out["parties"] = [
            {
                "id": str(pt.id),
                "party_kind": pt.party_kind,
                "name": pt.name,
                "email": pt.email,
                "role_label": pt.role_label,
            }
            for pt in parties
        ]
        sigs = (
            s.execute(
                select(SignatureRequest)
                .where(SignatureRequest.contract_id == c.id)
                .order_by(SignatureRequest.initiated_at.desc())
            )
            .scalars()
            .all()
        )
        out["signature_requests"] = [
            {
                "id": str(sr.id),
                "provider": sr.provider,
                "provider_envelope_id": sr.provider_envelope_id,
                "status": sr.status,
                "signers": sr.signers,
                "has_evidence": sr.evidence_storage_key is not None,
                "evidence_sha256": sr.evidence_sha256,
                "initiated_at": sr.initiated_at.isoformat(),
                "completed_at": sr.completed_at.isoformat() if sr.completed_at else None,
            }
            for sr in sigs
        ]
        if ext:
            cur = s.get(ContractVersion, c.current_version_id) if c.current_version_id else None
            out["current_version"] = _version_view(cur) if cur else None
            return out

        versions = list(
            s.execute(
                select(ContractVersion)
                .where(ContractVersion.contract_id == c.id)
                .order_by(ContractVersion.version_no.desc())
            ).scalars()
        )
        out["versions"] = [_version_view(v) for v in versions]
        if c.current_version_id:
            clauses = s.execute(
                select(ContractClause)
                .where(ContractClause.contract_version_id == c.current_version_id)
                .order_by(ContractClause.created_at)
            ).scalars()
            out["clauses"] = [_clause_view(cl) for cl in clauses]
            approvals = s.execute(
                select(ContractApproval)
                .where(ContractApproval.contract_version_id == c.current_version_id)
                .order_by(ContractApproval.stage_no)
            ).scalars()
            out["approvals"] = [_approval_view(a) for a in approvals]
        else:
            out["clauses"] = []
            out["approvals"] = []

        linked = s.execute(
            select(Contract)
            .where(Contract.parent_contract_id == c.id)
            .order_by(Contract.created_at)
        ).scalars()
        out["amendments_and_renewals"] = [
            {"id": str(lk.id), "title": lk.title, "kind": lk.relationship_kind, "status": lk.status}
            for lk in linked
        ]
        return out


def update_contract(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    fields: dict[str, Any],
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status not in EDITABLE_STATUSES:
            raise InvalidTransition(
                f"contract cannot be edited in state {c.status}",
                code="CONTRACT_NOT_EDITABLE",
            )
        for k in (
            "title",
            "value_amount",
            "value_currency",
            "start_on",
            "end_on",
            "renewal_on",
            "notice_days",
        ):
            if k in fields and fields[k] is not None:
                val = fields[k]
                if k == "title":
                    val = str(val).strip()
                elif k == "value_currency":
                    val = str(val).upper()
                setattr(c, k, val)
        if c.start_on and c.end_on and c.end_on < c.start_on:
            raise ValidationFailed("end_on must be on or after start_on")
        c.updated_at = now_utc()
        audit_event(s, p, "contract.updated", "contract", c.id, {"fields": sorted(fields)})
        return _contract_view(c)


# --------------------------------------------------------------- versions & diffs


def create_version(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    body_text: str,
    summary: str | None = None,
    clause_library_item_ids: tuple[uuid.UUID, ...] = (),
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if not body_text.strip():
        raise ValidationFailed("body_text is required")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status not in (EDITABLE_STATUSES | {"renewing"}):
            raise InvalidTransition(
                f"cannot create a new version while contract is {c.status}",
                code="CONTRACT_NOT_EDITABLE",
            )
        next_no = c.current_version_no + 1
        prev_id = c.current_version_id
        v = ContractVersion(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            version_no=next_no,
            body_text=body_text,
            summary=summary.strip() if summary else None,
            created_by=p.user_id,
        )
        s.add(v)
        s.flush()

        # Copy existing clauses unless replaced, and append any newly attached library clauses.
        if prev_id is not None:
            prev_clauses = s.execute(
                select(ContractClause).where(ContractClause.contract_version_id == prev_id)
            ).scalars()
            for cl in prev_clauses:
                s.add(
                    ContractClause(
                        tenant_id=p.tenant_id,
                        contract_version_id=v.id,
                        clause_library_item_id=cl.clause_library_item_id,
                        clause_type=cl.clause_type,
                        title=cl.title,
                        body=cl.body,
                        source=cl.source,
                        status=cl.status,
                        created_by=p.user_id,
                    )
                )
        for cid in clause_library_item_ids:
            lib = s.get(ClauseLibraryItem, cid)
            if lib is None or lib.status != "approved":
                raise ValidationFailed("attached clause library item must exist and be approved")
            s.add(
                ContractClause(
                    tenant_id=p.tenant_id,
                    contract_version_id=v.id,
                    clause_library_item_id=lib.id,
                    clause_type=lib.category,
                    title=lib.title,
                    body=lib.body,
                    source="template",
                    created_by=p.user_id,
                )
            )

        c.current_version_id = v.id
        c.current_version_no = next_no
        c.updated_at = now_utc()
        _run_analysis(s, c, v)
        audit_event(s, p, "contract.version_created", "contract", c.id, {"version_no": next_no})
        return _version_view(v)


def compare_versions(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    from_version: int,
    to_version: int,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        v1 = s.execute(
            select(ContractVersion).where(
                ContractVersion.contract_id == contract_id,
                ContractVersion.version_no == from_version,
            )
        ).scalar_one_or_none()
        v2 = s.execute(
            select(ContractVersion).where(
                ContractVersion.contract_id == contract_id,
                ContractVersion.version_no == to_version,
            )
        ).scalar_one_or_none()
        if v1 is None or v2 is None:
            raise NotFound("contract version not found")
        diff_lines = list(
            difflib.unified_diff(
                v1.body_text.splitlines(),
                v2.body_text.splitlines(),
                fromfile=f"v{v1.version_no}",
                tofile=f"v{v2.version_no}",
                lineterm="",
            )
        )
        added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
        removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
        return {
            "contract_id": str(contract_id),
            "from_version": from_version,
            "to_version": to_version,
            "added_lines": added,
            "removed_lines": removed,
            "diff": diff_lines,
        }


def upload_version_document(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    version_no: int,
    filename: str | None,
    data: bytes,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    content_type = validate_contract_upload(data, ctx.settings.max_upload_bytes)
    name = safe_filename(filename)
    sha = hashlib.sha256(data).hexdigest()
    store = ctx.objects

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status not in (EDITABLE_STATUSES | {"renewing"}):
            raise InvalidTransition(
                "documents can only be attached while contract is editable",
                code="CONTRACT_NOT_EDITABLE",
            )
        v = s.execute(
            select(ContractVersion).where(
                ContractVersion.contract_id == c.id,
                ContractVersion.version_no == version_no,
            )
        ).scalar_one_or_none()
        if v is None:
            raise NotFound("contract version not found")
        if v.frozen:
            raise InvalidTransition("frozen version cannot be modified", code="VERSION_FROZEN")
        old_doc_id = v.document_id
        doc_id = uuid.uuid4()
        key = tenant_key(p.tenant_id, f"contract-{doc_id}")
        v.document_id = doc_id
        v.document_filename = name
        v.document_content_type = content_type
        v.document_size_bytes = len(data)
        v.document_sha256 = sha
        v.document_status = "quarantined"
        store.put(store.quarantine, key, data)
        if old_doc_id is not None:
            emit_event(
                s,
                p.tenant_id,
                p.correlation_id,
                "document.invalidated",
                {
                    "source_module": "contracts",
                    "source_document_id": str(old_doc_id),
                    "reason": "replaced",
                },
            )
        audit_event(
            s, p, "contract.document_uploaded", "contract_version", v.id, {"version_no": version_no}
        )

    verdict = (scanner_for(ctx.settings) if ctx.settings.env == "production" else SCANNER).scan(
        data, content_type
    )
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v2 = s.execute(
            select(ContractVersion).where(
                ContractVersion.contract_id == contract_id,
                ContractVersion.version_no == version_no,
            )
        ).scalar_one()
        v2.scan_result = verdict.detail
        if not verdict.clean:
            v2.document_status = "rejected"
            v2.analysis_status = "failed"
            store.delete(store.quarantine, key)
            audit_event(
                s,
                p,
                "contract.document_rejected",
                "contract_version",
                v2.id,
                {"reason": verdict.detail},
            )
            emit_event(
                s,
                p.tenant_id,
                p.correlation_id,
                "document.invalidated",
                {
                    "source_module": "contracts",
                    "source_document_id": str(doc_id),
                    "source_sha256": v2.document_sha256,
                    "reason": "rejected",
                },
            )
            return _version_view(v2)
        store.put(store.released, key, data)
        store.delete(store.quarantine, key)
        v2.document_status = "released"
        audit_event(s, p, "contract.document_released", "contract_version", v2.id)

        extracted = (
            extract_docx_text(data)
            if content_type == DOCX_MIME
            else extract_text(data, content_type)
        )
        c2 = s.get(Contract, contract_id)
        assert c2 is not None
        if extracted:
            _run_analysis(s, c2, v2, extracted)
        else:
            v2.analysis_status = "manual_required"
        return _version_view(v2)


def download_version_document(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID, version_no: int
) -> tuple[bytes, str, str]:
    check_perm(ctx, p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        v = s.execute(
            select(ContractVersion).where(
                ContractVersion.contract_id == c.id,
                ContractVersion.version_no == version_no,
            )
        ).scalar_one_or_none()
        if v is None or v.document_id is None or v.document_status != "released":
            raise NotFound("document not found")
        audit_event(s, p, "contract.document_downloaded", "contract_version", v.id)
        key = tenant_key(p.tenant_id, f"contract-{v.document_id}")
        name = v.document_filename or "contract"
        ctype = v.document_content_type or "application/octet-stream"
    return ctx.objects.get(ctx.objects.released, key), name, ctype


# --------------------------------------------------------------- clauses & comments


def add_clause(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    clause_type: str,
    title: str,
    body: str,
    clause_library_item_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status not in EDITABLE_STATUSES or c.current_version_id is None:
            raise InvalidTransition("clauses can only be added to editable contracts")
        if clause_library_item_id is not None:
            lib = s.get(ClauseLibraryItem, clause_library_item_id)
            if lib is None or lib.status != "approved":
                raise ValidationFailed("clause library item must exist and be approved")
        cl = ContractClause(
            tenant_id=p.tenant_id,
            contract_version_id=c.current_version_id,
            clause_library_item_id=clause_library_item_id,
            clause_type=clause_type.strip().lower(),
            title=title.strip(),
            body=body,
            source="template" if clause_library_item_id else "human",
            created_by=p.user_id,
        )
        s.add(cl)
        s.flush()
        audit_event(s, p, "contract.clause_added", "contract_clause", cl.id)
        return _clause_view(cl)


def list_comments(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        rows = s.execute(
            select(ContractComment)
            .where(ContractComment.contract_id == c.id)
            .order_by(ContractComment.created_at)
        ).scalars()
        return [_comment_view(cm) for cm in rows]


def add_comment(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    body: str,
    *,
    parent_comment_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    if not body.strip():
        raise ValidationFailed("comment body is required")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.current_version_id is None:
            raise ValidationFailed("contract has no active version")
        if parent_comment_id is not None:
            parent = s.get(ContractComment, parent_comment_id)
            if parent is None or parent.contract_id != c.id:
                raise NotFound("parent comment not found")
        cm = ContractComment(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            contract_version_id=c.current_version_id,
            author_id=p.user_id,
            body=body.strip(),
            parent_comment_id=parent_comment_id,
        )
        s.add(cm)
        s.flush()
        audit_event(s, p, "contract.comment_added", "contract_comment", cm.id)
        return _comment_view(cm)


def resolve_comment(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID, comment_id: uuid.UUID
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        cm = s.get(ContractComment, comment_id)
        if cm is None or cm.contract_id != contract_id:
            raise NotFound("comment not found")
        cm.resolved = True
        cm.resolved_by = p.user_id
        cm.resolved_at = now_utc()
        audit_event(s, p, "contract.comment_resolved", "contract_comment", cm.id)
        return _comment_view(cm)


# --------------------------------------------------------------- lifecycle & approvals


def _build_approval_stages(
    s: Session,
    c: Contract,
    tenant: Tenant | None,
    custom_stages: list[tuple[str, str]] | None,
    approval_mode: str = "sequential",
) -> list[ContractApproval]:
    if approval_mode not in ("sequential", "parallel"):
        raise ValidationFailed("approval_mode must be sequential or parallel")
    if custom_stages:
        for _, role_key in custom_stages:
            if role_key not in ROLES or role_key == "external_vendor":
                raise ValidationFailed(f"invalid approval role: {role_key}")
        spec = custom_stages
    else:
        threshold = tenant.contract_approval_threshold if tenant else Decimal("100000.00")
        spec = default_stages_for_value(c.value_amount, threshold)

    assert c.current_version_id is not None
    # Remove any unapproved stages from an earlier aborted cycle on the same version.
    existing = list(
        s.execute(
            select(ContractApproval).where(
                ContractApproval.contract_version_id == c.current_version_id
            )
        ).scalars()
    )
    if existing and any(a.status == "approved" for a in existing):
        raise Conflict(
            "create a new version before re-submitting a partially approved version",
            code="VERSION_NEEDS_REVISION",
        )
    for old in existing:
        s.delete(old)
    s.flush()

    created: list[ContractApproval] = []
    for idx, (stage_name, role_key) in enumerate(spec, start=1):
        row = ContractApproval(
            tenant_id=c.tenant_id,
            contract_id=c.id,
            contract_version_id=c.current_version_id,
            stage_no=idx,
            stage_name=stage_name,
            required_role=role_key,
            approval_mode=approval_mode,
        )
        s.add(row)
        created.append(row)
    return created


def transition(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    action: str,
    *,
    reason: str | None = None,
    stages: list[tuple[str, str]] | None = None,
    approval_mode: str = "sequential",
) -> dict[str, Any]:
    if action not in TRANSITIONS:
        raise NotFound("unknown contract action")
    check_perm(ctx, p, ACTION_PERMISSION[action])
    if action in REASON_REQUIRED and not (reason and reason.strip()):
        raise ValidationFailed("a reason is required for this action")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        allowed_from, to_state = TRANSITIONS[action]
        if c.status not in allowed_from:
            raise InvalidTransition(f"cannot {action} a contract in state {c.status}")
        if action in ("submit-review", "submit-approval") and c.vendor_status_flag != "active":
            raise ValidationFailed(
                "vendor is not active",
                code="VENDOR_NOT_ACTIVE",
            )
        if action == "submit-approval":
            tenant = s.get(Tenant, p.tenant_id)
            _build_approval_stages(s, c, tenant, stages, approval_mode=approval_mode)
            emit_event(
                s,
                p.tenant_id,
                p.correlation_id,
                "contract.review.requested",
                {"contract_id": str(c.id), "version_no": c.current_version_no},
            )
        if action == "complete-renewal" and c.current_version_id is not None:
            ver = s.get(ContractVersion, c.current_version_id)
            if ver is not None:
                ver.frozen = True

        prev = c.status
        c.status = to_state
        c.status_reason = reason.strip() if reason else None
        c.updated_at = now_utc()
        audit_event(
            s,
            p,
            f"contract.{action.replace('-', '_')}",
            "contract",
            c.id,
            {"from": prev, "to": to_state, "has_reason": bool(reason)},
        )
        return _contract_view(c)


def approve_stage(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    decision: str,
    comment: str | None = None,
    stage_no: int | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.approve")
    if decision not in ("approve", "reject"):
        raise ValidationFailed("decision must be approve or reject")
    if decision == "reject" and not (comment and comment.strip()):
        raise ValidationFailed("a comment is required to reject an approval stage")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status != "pending_approval":
            raise InvalidTransition("contract is not pending approval")
        if c.vendor_status_flag != "active":
            raise ValidationFailed("vendor is not active", code="VENDOR_NOT_ACTIVE")
        assert c.current_version_id is not None
        ver = s.get(ContractVersion, c.current_version_id)
        assert ver is not None

        stages = list(
            s.execute(
                select(ContractApproval)
                .where(ContractApproval.contract_version_id == ver.id)
                .order_by(ContractApproval.stage_no)
            ).scalars()
        )
        pending = [st for st in stages if st.status == "pending"]
        if not pending:
            raise InvalidTransition("no pending approval stage remains")
        if stage_no is not None and any(st.approval_mode == "parallel" for st in pending):
            matched = [st for st in pending if st.stage_no == stage_no]
            if not matched:
                raise NotFound("pending approval stage not found")
            current_stage = matched[0]
        else:
            current_stage = pending[0]

        roles = caller_roles(s, p.membership_id)
        is_delegate = current_stage.delegated_to_user_id == p.user_id
        if (
            not is_delegate
            and current_stage.required_role not in roles
            and "tenant_admin" not in roles
        ):
            raise Forbidden(
                f"this stage requires role {current_stage.required_role}",
                required_role=current_stage.required_role,
            )

        tenant = s.get(Tenant, p.tenant_id)
        if decision == "approve":
            if tenant is not None and tenant.contract_four_eyes and ver.created_by == p.user_id:
                raise Conflict(
                    "four-eyes policy: approver must differ from the version author",
                    code="FOUR_EYES_REQUIRED",
                )
            prior_approvers = {st.approver_id for st in stages if st.status == "approved"}
            if p.user_id in prior_approvers:
                raise Conflict(
                    "sequential multi-stage approvals require distinct approvers",
                    code="DISTINCT_APPROVER_REQUIRED",
                )

        current_stage.status = "approved" if decision == "approve" else "rejected"
        current_stage.approver_id = p.user_id
        current_stage.comment = comment.strip() if comment else None
        current_stage.decided_at = now_utc()

        if decision == "reject":
            c.status = "changes_requested"
            c.status_reason = comment.strip() if comment else None
            c.updated_at = now_utc()
            audit_event(
                s,
                p,
                "contract.approval_rejected",
                "contract",
                c.id,
                {"stage_no": current_stage.stage_no},
            )
            emit_event(
                s,
                p.tenant_id,
                p.correlation_id,
                "contract.approval.rejected",
                {"contract_id": str(c.id), "version_no": ver.version_no},
            )
            return _contract_view(c)

        remaining = [st for st in stages if st.status == "pending"]
        if not remaining:
            ver.frozen = True
            c.status = "approved"
            c.status_reason = None
            c.updated_at = now_utc()
            emit_event(
                s,
                p.tenant_id,
                p.correlation_id,
                "contract.approval.completed",
                {
                    "contract_id": str(c.id),
                    "version_no": ver.version_no,
                    "approver_id": str(p.user_id),
                },
            )
        audit_event(
            s,
            p,
            "contract.stage_approved",
            "contract",
            c.id,
            {"stage_no": current_stage.stage_no, "final": not remaining},
        )
        return _contract_view(c)


# --------------------------------------------------------------- AI suggestions


def list_suggestions(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID, status: str | None = None
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "ai.job.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        q = select(ContractAiSuggestion).where(ContractAiSuggestion.contract_id == c.id)
        if status:
            q = q.where(ContractAiSuggestion.status == status)
        return [
            _suggestion_view(a)
            for a in s.execute(q.order_by(ContractAiSuggestion.created_at)).scalars()
        ]


def review_suggestion(
    ctx: PlatformContext, p: Principal, suggestion_id: uuid.UUID, decision: str
) -> dict[str, Any]:
    check_perm(ctx, p, "ai.result.review")
    if decision not in ("accept", "reject"):
        raise ValidationFailed("decision must be accept or reject")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        a = s.get(ContractAiSuggestion, suggestion_id)
        if a is None:
            raise NotFound("suggestion not found")
        if a.status != "pending":
            raise Conflict("suggestion was already reviewed")
        c = scope_contract(s, p, a.contract_id)
        applied = False
        if decision == "accept" and a.clause_type and c.status in EDITABLE_STATUSES:
            s.add(
                ContractClause(
                    tenant_id=p.tenant_id,
                    contract_version_id=a.contract_version_id,
                    clause_type=a.clause_type,
                    title=a.clause_type.replace("_", " ").title(),
                    body=a.evidence or (a.value or a.clause_type),
                    source="ai_suggestion_accepted",
                    status="accepted",
                    created_by=p.user_id,
                )
            )
            applied = True
        a.status = "accepted" if decision == "accept" else "rejected"
        a.reviewed_by = p.user_id
        a.reviewed_at = now_utc()
        audit_event(
            s,
            p,
            f"contract.ai_suggestion.{a.status}",
            "contract_ai_suggestion",
            a.id,
            {"kind": a.kind, "applied": applied, "method": a.method},
        )
        return _suggestion_view(a)


# --------------------------------------------------------------- dashboard


def dashboard(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.execute(select(Contract.status, func.count()).group_by(Contract.status)).all()
        counts = {r[0]: int(r[1]) for r in rows}
        horizon = date.today() + timedelta(days=30)
        expiring_soon = s.execute(
            select(func.count())
            .select_from(Contract)
            .where(
                Contract.end_on.is_not(None),
                Contract.end_on <= horizon,
                Contract.status.in_(("executed", "renewing")),
            )
        ).scalar_one()
        flagged = s.execute(
            select(func.count())
            .select_from(Contract)
            .where(Contract.vendor_status_flag != "active", Contract.status != "archived")
        ).scalar_one()
        open_obligations = s.execute(
            select(func.count())
            .select_from(ContractObligation)
            .where(ContractObligation.status == "open")
        ).scalar_one()
        overdue_obligations = s.execute(
            select(func.count())
            .select_from(ContractObligation)
            .where(
                ContractObligation.status == "open",
                ContractObligation.due_on < func.current_date(),
            )
        ).scalar_one()
        return {
            "by_status": counts,
            "awaiting_approval": counts.get("pending_approval", 0),
            "out_for_signature": counts.get("out_for_signature", 0)
            + counts.get("partially_signed", 0),
            "expiring_within_30_days": int(expiring_soon),
            "flagged_vendor_contracts": int(flagged),
            "open_obligations": int(open_obligations),
            "overdue_obligations": int(overdue_obligations),
        }


def obligation_reminder_recipients(s: Session, owner_id: uuid.UUID) -> list[str]:
    from trust.platform.identity.models import AppUser

    rows = s.execute(
        select(AppUser.email)
        .join(Membership, Membership.user_id == AppUser.id)
        .where(
            Membership.status == "active",
            or_(AppUser.id == owner_id),
        )
    ).scalars()
    return list(rows)


def send_reminder_mail(
    ctx: PlatformContext, recipients: list[str], subject: str, body: str
) -> None:
    for r in recipients:
        ctx.mailer.send(Email(r, subject, body))
