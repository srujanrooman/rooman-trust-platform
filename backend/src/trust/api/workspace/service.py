"""Workspace dashboard aggregation and tenant-scoped global search."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import String, func, or_, select

from trust.modules.contracts.models import Contract, ContractApproval, ContractObligation
from trust.modules.documents.models import (
    DocumentChunk,
    DocumentExtraction,
    LibraryDocument,
    LibraryShare,
)
from trust.modules.forms.models import (
    Form,
    FormApprovalStage,
    FormAttachment,
    FormSubmission,
    FormWebhookDelivery,
)
from trust.modules.privacy_compliance.models import ComplianceControl, PrivacyRequest
from trust.modules.vault.models import VaultGrant, VaultItem, VaultRotationJob
from trust.modules.vendors.models import Vendor, VendorDocument
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.models import AppUser
from trust.platform.integrations.models import (
    PlatformApiKey,
    PlatformIntegrationWebhook,
    PlatformWebhookDelivery,
)
from trust.platform.security_audit.models import SecurityEvent, SecurityNotificationDelivery
from trust.platform.tenancy.models import Membership
from trust.shared.db import tenant_session
from trust.shared.errors import ValidationFailed

VALID_SEARCH_CATEGORIES = frozenset(
    {"all", "contracts", "forms", "submissions", "vendors", "documents", "vault", "users"}
)


def _now() -> datetime:
    return datetime.now(UTC)


def get_workspace_dashboard(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    """Return permission-filtered, tenant-isolated cross-module KPIs, deadlines, approvals & activity."""
    perms = p.permissions
    now = _now()
    today = date.today()
    in_30d = today + timedelta(days=30)
    in_14d = today + timedelta(days=14)
    in_14d_dt = now + timedelta(days=14)
    seven_days_ago = now - timedelta(days=7)

    result: dict[str, Any] = {
        "contracts": None,
        "forms": None,
        "vault": None,
        "vendors": None,
        "documents": None,
        "privacy": None,
        "integrations": None,
        "pending_approvals": [],
        "upcoming_deadlines": [],
        "activity_timeline": [],
    }

    pending_approvals: list[dict[str, Any]] = []
    upcoming_deadlines: list[dict[str, Any]] = []

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        if "contract.read" in perms:
            c_total = s.scalar(select(func.count()).select_from(Contract)) or 0
            c_active = (
                s.scalar(
                    select(func.count()).select_from(Contract).where(Contract.status == "active")
                )
                or 0
            )
            c_pending = (
                s.scalar(
                    select(func.count())
                    .select_from(ContractApproval)
                    .where(ContractApproval.status == "pending")
                )
                or 0
            )
            c_expiring = (
                s.scalar(
                    select(func.count())
                    .select_from(Contract)
                    .where(
                        Contract.status == "active",
                        Contract.end_on.is_not(None),
                        Contract.end_on >= today,
                        Contract.end_on <= in_30d,
                    )
                )
                or 0
            )
            c_overdue_obl = (
                s.scalar(
                    select(func.count())
                    .select_from(ContractObligation)
                    .where(
                        ContractObligation.status == "open",
                        ContractObligation.due_on < today,
                    )
                )
                or 0
            )
            c_recent = s.scalars(
                select(Contract).order_by(Contract.updated_at.desc()).limit(5)
            ).all()
            result["contracts"] = {
                "total": int(c_total),
                "active": int(c_active),
                "pending_approvals": int(c_pending),
                "expiring_soon": int(c_expiring),
                "overdue_obligations": int(c_overdue_obl),
                "recent": [
                    {
                        "id": str(c.id),
                        "title": c.title,
                        "status": c.status,
                        "end_on": c.end_on.isoformat() if c.end_on else None,
                    }
                    for c in c_recent
                ],
            }
            for ap in s.scalars(
                select(ContractApproval)
                .where(ContractApproval.status == "pending")
                .order_by(ContractApproval.created_at.desc())
                .limit(5)
            ).all():
                pending_approvals.append(
                    {
                        "kind": "contract_approval",
                        "id": str(ap.id),
                        "title": f"Contract approval (stage {ap.stage_no})",
                        "url": f"/contracts/{ap.contract_id}",
                        "created_at": ap.created_at.isoformat(),
                    }
                )
            for ob in s.scalars(
                select(ContractObligation)
                .where(ContractObligation.status == "open")
                .order_by(ContractObligation.due_on.asc())
                .limit(5)
            ).all():
                upcoming_deadlines.append(
                    {
                        "kind": "contract_obligation",
                        "id": str(ob.id),
                        "title": ob.title,
                        "due_on": ob.due_on.isoformat(),
                        "overdue": ob.due_on < today,
                        "url": f"/contracts/{ob.contract_id}",
                    }
                )

        if "form.read" in perms:
            f_total = s.scalar(select(func.count()).select_from(Form)) or 0
            f_published = (
                s.scalar(select(func.count()).select_from(Form).where(Form.status == "published"))
                or 0
            )
            f_subs = s.scalar(select(func.count()).select_from(FormSubmission)) or 0
            f_pending = (
                s.scalar(
                    select(func.count())
                    .select_from(FormApprovalStage)
                    .where(FormApprovalStage.status == "pending")
                )
                or 0
            )
            result["forms"] = {
                "total": int(f_total),
                "published": int(f_published),
                "submissions_total": int(f_subs),
                "pending_approvals": int(f_pending),
            }
            for stg in s.scalars(
                select(FormApprovalStage)
                .where(FormApprovalStage.status == "pending")
                .order_by(FormApprovalStage.created_at.desc())
                .limit(5)
            ).all():
                pending_approvals.append(
                    {
                        "kind": "form_approval",
                        "id": str(stg.id),
                        "title": f"Form submission approval ({stg.stage_name})",
                        "url": f"/form-submissions/{stg.submission_id}",
                        "created_at": stg.created_at.isoformat(),
                    }
                )

        if "vault.item.read_meta" in perms:
            v_active = (
                s.scalar(
                    select(func.count()).select_from(VaultItem).where(VaultItem.status == "active")
                )
                or 0
            )
            v_expiring = (
                s.scalar(
                    select(func.count())
                    .select_from(VaultItem)
                    .where(
                        VaultItem.status == "active",
                        VaultItem.rotation_due_on.is_not(None),
                        VaultItem.rotation_due_on <= in_14d,
                    )
                )
                or 0
            )
            v_rot_fail = (
                s.scalar(
                    select(func.count())
                    .select_from(VaultRotationJob)
                    .where(VaultRotationJob.status == "failed")
                )
                or 0
            )
            v_alerts = (
                s.scalar(
                    select(func.count())
                    .select_from(SecurityEvent)
                    .where(
                        SecurityEvent.severity.in_(["high", "critical"]),
                        SecurityEvent.occurred_at >= seven_days_ago,
                    )
                )
                or 0
            )
            v_mail_fail = (
                s.scalar(
                    select(func.count())
                    .select_from(SecurityNotificationDelivery)
                    .where(SecurityNotificationDelivery.status == "failed")
                )
                or 0
            )
            result["vault"] = {
                "total_active": int(v_active),
                "expiring_soon": int(v_expiring),
                "rotation_failures": int(v_rot_fail),
                "security_alerts": int(v_alerts + v_mail_fail),
            }
            for vg in s.scalars(
                select(VaultGrant)
                .where(VaultGrant.status == "requested")
                .order_by(VaultGrant.created_at.desc())
                .limit(5)
            ).all():
                pending_approvals.append(
                    {
                        "kind": "vault_grant",
                        "id": str(vg.id),
                        "title": "Vault secret reveal request",
                        "url": f"/vault/{vg.item_id}",
                        "created_at": vg.created_at.isoformat(),
                    }
                )
            for vi in s.scalars(
                select(VaultItem)
                .where(VaultItem.status == "active", VaultItem.rotation_due_on.is_not(None))
                .order_by(VaultItem.rotation_due_on.asc())
                .limit(5)
            ).all():
                if vi.rotation_due_on is not None:
                    upcoming_deadlines.append(
                        {
                            "kind": "vault_rotation",
                            "id": str(vi.id),
                            "title": f"Rotate credential: {vi.name}",
                            "due_on": vi.rotation_due_on.isoformat(),
                            "overdue": vi.rotation_due_on < today,
                            "url": f"/vault/{vi.id}",
                        }
                    )

        if "vendor.read" in perms:
            # Tenant scoping is enforced by the RLS-bound tenant_session; no cross-tenant rows.
            by_status: dict[str, int] = {
                str(r[0]): int(r[1])
                for r in s.execute(
                    select(Vendor.status, func.count()).group_by(Vendor.status)
                ).all()
            }
            by_risk: dict[str, int] = {
                str(r[0]): int(r[1])
                for r in s.execute(
                    select(Vendor.risk_tier, func.count())
                    .where(Vendor.risk_tier.is_not(None))
                    .group_by(Vendor.risk_tier)
                ).all()
            }
            result["vendors"] = {
                "total": int(sum(by_status.values())),
                "active": int(by_status.get("active", 0)),
                "pending_reviews": int(
                    by_status.get("submitted", 0) + by_status.get("in_review", 0)
                ),
                "risk_distribution": {str(k): int(v) for k, v in by_risk.items()},
            }

        if "vendor.read" in perms or "form.read" in perms or "contract.read" in perms:
            v_docs_count = (
                s.scalar(select(func.count()).select_from(VendorDocument)) or 0
                if "vendor.read" in perms
                else 0
            )
            f_docs_count = (
                s.scalar(select(func.count()).select_from(FormAttachment)) or 0
                if "form.read" in perms
                else 0
            )
            ext_count = s.scalar(select(func.count()).select_from(DocumentExtraction)) or 0
            recent_docs: list[dict[str, Any]] = []
            if "vendor.read" in perms:
                for d in s.scalars(
                    select(VendorDocument).order_by(VendorDocument.created_at.desc()).limit(5)
                ).all():
                    recent_docs.append(
                        {
                            "id": str(d.id),
                            "filename": d.filename,
                            "source": "vendor",
                            "status": d.status,
                            "url": f"/vendors/{d.vendor_id}",
                            "created_at": d.created_at.isoformat(),
                        }
                    )
            result["documents"] = {
                "total": int(v_docs_count + f_docs_count),
                "extracted_count": int(ext_count),
                "recent": recent_docs,
            }

        if "privacy.read" in perms:
            open_dsars = (
                s.scalar(
                    select(func.count())
                    .select_from(PrivacyRequest)
                    .where(~PrivacyRequest.status.in_(["fulfilled", "rejected", "closed"]))
                )
                or 0
            )
            unresolved_ctrls = (
                s.scalar(
                    select(func.count())
                    .select_from(ComplianceControl)
                    .where(~ComplianceControl.status.in_(["compliant", "implemented"]))
                )
                or 0
            )
            due_dsars = (
                s.scalar(
                    select(func.count())
                    .select_from(PrivacyRequest)
                    .where(
                        ~PrivacyRequest.status.in_(["fulfilled", "rejected", "closed"]),
                        PrivacyRequest.due_at <= in_14d_dt,
                    )
                )
                or 0
            )
            result["privacy"] = {
                "open_dsars": int(open_dsars),
                "unresolved_findings": int(unresolved_ctrls),
                "upcoming_deadlines": int(due_dsars),
            }

        if "tenant.admin" in perms:
            api_keys_active = (
                s.scalar(
                    select(func.count())
                    .select_from(PlatformApiKey)
                    .where(PlatformApiKey.revoked_at.is_(None))
                )
                or 0
            )
            webhooks_total = (
                s.scalar(select(func.count()).select_from(PlatformIntegrationWebhook)) or 0
            )
            failed_plat_deliv = (
                s.scalar(
                    select(func.count())
                    .select_from(PlatformWebhookDelivery)
                    .where(PlatformWebhookDelivery.status == "failed")
                )
                or 0
            )
            failed_form_deliv = (
                s.scalar(
                    select(func.count())
                    .select_from(FormWebhookDelivery)
                    .where(FormWebhookDelivery.status == "failed")
                )
                or 0
            )
            result["integrations"] = {
                "active_api_keys": int(api_keys_active),
                "webhooks_total": int(webhooks_total),
                "failed_deliveries": int(failed_plat_deliv + failed_form_deliv),
            }

        if "audit.read" in perms:
            audits = s.scalars(
                select(AuditEvent).order_by(AuditEvent.occurred_at.desc()).limit(10)
            ).all()
            result["activity_timeline"] = [
                {
                    "id": str(a.id),
                    "action": a.action,
                    "resource_kind": a.resource_kind,
                    "outcome": a.outcome,
                    "occurred_at": a.occurred_at.isoformat(),
                }
                for a in audits
            ]

    pending_approvals.sort(key=lambda x: x["created_at"], reverse=True)
    upcoming_deadlines.sort(key=lambda x: x["due_on"])
    result["pending_approvals"] = pending_approvals[:10]
    result["upcoming_deadlines"] = upcoming_deadlines[:10]
    return result


def search_workspace(
    ctx: PlatformContext,
    p: Principal,
    *,
    query: str,
    category: str = "all",
    limit: int = 20,
    offset: int = 0,
    folder_id: uuid.UUID | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Tenant-isolated, permission-checked global search across workspace entities (metadata only)."""
    clean_q = query.strip()
    if len(clean_q) < 2:
        raise ValidationFailed("search query must be at least 2 characters")
    cat = category.strip().lower() or "all"
    if cat not in VALID_SEARCH_CATEGORIES:
        raise ValidationFailed(f"unsupported search category '{category}'")
    bounded_limit = max(1, min(limit, 50))
    bounded_offset = max(0, offset)
    pattern = f"%{clean_q}%"
    perms = p.permissions
    hits: list[dict[str, Any]] = []

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        if cat in ("all", "contracts") and "contract.read" in perms:
            for c in s.scalars(
                select(Contract)
                .where(or_(Contract.title.ilike(pattern), Contract.contract_type.ilike(pattern)))
                .order_by(Contract.updated_at.desc())
                .limit(20)
            ).all():
                hits.append(
                    {
                        "category": "contracts",
                        "id": str(c.id),
                        "title": c.title,
                        "subtitle": c.contract_type,
                        "status": c.status,
                        "url": f"/contracts/{c.id}",
                    }
                )

        if cat in ("all", "forms") and "form.read" in perms:
            for f in s.scalars(
                select(Form)
                .where(or_(Form.title.ilike(pattern), Form.key.ilike(pattern)))
                .order_by(Form.updated_at.desc())
                .limit(20)
            ).all():
                hits.append(
                    {
                        "category": "forms",
                        "id": str(f.id),
                        "title": f.title,
                        "subtitle": f.key,
                        "status": f.status,
                        "url": f"/forms/{f.id}",
                    }
                )

        if cat in ("all", "submissions") and "form.read" in perms:
            for sub in s.scalars(
                select(FormSubmission)
                .where(
                    or_(
                        FormSubmission.status.ilike(pattern),
                        FormSubmission.respondent_email.ilike(pattern),
                    )
                )
                .order_by(FormSubmission.created_at.desc())
                .limit(20)
            ).all():
                hits.append(
                    {
                        "category": "submissions",
                        "id": str(sub.id),
                        "title": f"Submission {str(sub.id)[:8]}",
                        "subtitle": sub.respondent_email
                        or ("anonymous" if sub.is_anonymous else "internal"),
                        "status": sub.status,
                        "url": f"/form-submissions/{sub.id}",
                    }
                )

        if cat in ("all", "vendors") and "vendor.read" in perms:
            for v in s.scalars(
                select(Vendor)
                .where(or_(Vendor.legal_name.ilike(pattern), Vendor.display_name.ilike(pattern)))
                .order_by(Vendor.updated_at.desc())
                .limit(20)
            ).all():
                hits.append(
                    {
                        "category": "vendors",
                        "id": str(v.id),
                        "title": v.display_name or v.legal_name,
                        "subtitle": f"Risk: {v.risk_tier or 'unrated'}",
                        "status": v.status,
                        "url": f"/vendors/{v.id}",
                    }
                )

        if cat in ("all", "documents") and "document.read" in perms:
            # Accessible library documents: owner OR share (document-level authorization)
            accessible_stmt = select(LibraryDocument).where(
                LibraryDocument.tenant_id == p.tenant_id,
                or_(
                    LibraryDocument.owner_id == p.user_id,
                    LibraryDocument.id.in_(
                        select(LibraryShare.document_id).where(LibraryShare.user_id == p.user_id)
                    ),
                ),
            )

            # Metadata match: name, description, tags (among accessible docs)
            meta_hits = s.scalars(
                accessible_stmt.where(
                    or_(
                        LibraryDocument.name.ilike(pattern),
                        LibraryDocument.description.ilike(pattern),
                        LibraryDocument.tags.cast(String).ilike(pattern),
                    )
                ).order_by(LibraryDocument.updated_at.desc())
            ).all()

            # Content match: extracted content via FTS (among accessible docs)
            extracted_doc_ids = s.scalars(
                select(DocumentExtraction.source_document_id)
                .join(
                    DocumentChunk,
                    (DocumentChunk.extraction_id == DocumentExtraction.id)
                    & (DocumentChunk.tenant_id == DocumentExtraction.tenant_id),
                )
                .distinct()
                .where(
                    DocumentExtraction.tenant_id == p.tenant_id,
                    DocumentExtraction.source_module == "documents",
                    DocumentExtraction.active.is_(True),
                    DocumentExtraction.source_document_id.in_(
                        select(LibraryDocument.id).where(
                            LibraryDocument.tenant_id == p.tenant_id,
                            or_(
                                LibraryDocument.owner_id == p.user_id,
                                LibraryDocument.id.in_(
                                    select(LibraryShare.document_id).where(
                                        LibraryShare.user_id == p.user_id
                                    )
                                ),
                            ),
                        )
                    ),
                    DocumentChunk.tsv.op("@@")(func.plainto_tsquery("english", clean_q)),
                )
            ).all()

            content_hits = []
            if extracted_doc_ids:
                for d in s.scalars(
                    accessible_stmt.where(LibraryDocument.id.in_(extracted_doc_ids)).order_by(
                        LibraryDocument.updated_at.desc()
                    )
                ).all():
                    content_hits.append(d)

            # Combine, dedupe by ID, preserving order (metadata first, then content-only)
            seen = set()
            all_hits = []
            for d in list(meta_hits) + list(content_hits):
                if d.id not in seen:
                    seen.add(d.id)
                    all_hits.append(d)

            # Apply folder/status filters on the combined set
            filtered = all_hits
            if folder_id:
                filtered = [d for d in filtered if d.folder_id == folder_id]
            if status and status != "all":
                filtered = [d for d in filtered if d.status == status]
            else:
                filtered = [d for d in filtered if d.status != "trash"]

            for d in filtered[:20]:
                hits.append(
                    {
                        "category": "documents",
                        "id": str(d.id),
                        "title": d.name,
                        "subtitle": (f"Folder: {d.folder_id}" if d.folder_id else "Root folder"),
                        "status": d.status,
                        "url": f"/documents/{d.id}",
                    }
                )

        if cat in ("all", "documents") and "vendor.read" in perms:
            for vd in s.scalars(
                select(VendorDocument)
                .where(
                    or_(
                        VendorDocument.filename.ilike(pattern),
                        VendorDocument.doc_type.ilike(pattern),
                    )
                )
                .order_by(VendorDocument.created_at.desc())
                .limit(20)
            ).all():
                hits.append(
                    {
                        "category": "documents",
                        "id": str(vd.id),
                        "title": vd.filename,
                        "subtitle": vd.doc_type,
                        "status": vd.status,
                        "url": f"/vendors/{vd.vendor_id}",
                    }
                )

        if cat in ("all", "vault") and "vault.item.read_meta" in perms:
            # Metadata only: never match or return secret ciphertext/plaintext
            for vi in s.scalars(
                select(VaultItem)
                .where(or_(VaultItem.name.ilike(pattern), VaultItem.kind.ilike(pattern)))
                .order_by(VaultItem.updated_at.desc())
                .limit(20)
            ).all():
                hits.append(
                    {
                        "category": "vault",
                        "id": str(vi.id),
                        "title": vi.name,
                        "subtitle": vi.kind,
                        "status": vi.status,
                        "url": f"/vault/{vi.id}",
                    }
                )

        if cat in ("all", "users") and "user.read" in perms:
            rows = s.execute(
                select(Membership, AppUser)
                .join(AppUser, AppUser.id == Membership.user_id)
                .where(
                    or_(
                        AppUser.display_name.ilike(pattern),
                        AppUser.email.ilike(pattern),
                    )
                )
                .limit(20)
            ).all()
            for m, u in rows:
                hits.append(
                    {
                        "category": "users",
                        "id": str(m.id),
                        "title": u.display_name,
                        "subtitle": u.email,
                        "status": m.status,
                        "url": "/team",
                    }
                )

    total = len(hits)
    page = hits[bounded_offset : bounded_offset + bounded_limit]
    return {"query": clean_q, "category": cat, "total": total, "items": page}
