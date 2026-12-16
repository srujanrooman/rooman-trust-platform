"""Enterprise contracts capabilities: authoring, collaboration, negotiation, approvals, signatures, lifecycle, calendar, analytics, and notifications."""

from __future__ import annotations

import csv
import hashlib
import io
import secrets
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trust.modules.contracts._common import (
    InvalidTransition,
    audit_event,
    caller_roles,
    check_perm,
    emit_event,
    is_external,
    now_utc,
    render_template,
    require_mutable,
    scope_contract,
)
from trust.modules.contracts.analysis import REQUIRED_CLAUSES_BY_TYPE
from trust.modules.contracts.catalogue import EDITABLE_STATUSES
from trust.modules.contracts.documents import (
    DOCX_MIME,
    PREDEFINED_TEMPLATES,
    build_docx_bytes,
    build_pdf_bytes,
    extract_docx_text,
    sanitize_rich_html,
    validate_contract_document,
    validate_contract_upload,
)
from trust.modules.contracts.models import (
    ClauseLibraryItem,
    Contract,
    ContractApproval,
    ContractClause,
    ContractCollaborator,
    ContractComment,
    ContractNegotiationRound,
    ContractNotification,
    ContractNotificationPreference,
    ContractObligation,
    ContractRedline,
    ContractShareLink,
    ContractTemplate,
    ContractVersion,
    SignatureRequest,
)
from trust.platform.audit.models import AuditEvent
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.models import MembershipRole, RolePermission
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.models import AppUser
from trust.platform.identity.passwords import hash_password, verify_password
from trust.platform.tenancy.models import Membership
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, Unauthenticated, ValidationFailed
from trust.shared.files import SignatureScanner, safe_filename, scanner_for
from trust.shared.storage import tenant_key

SCANNER = SignatureScanner()


def _sha256_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _create_notification(
    s: Session,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    contract_id: uuid.UUID | None,
    kind: str,
    title: str,
    body: str,
    idempotency_key: str,
    ctx: PlatformContext | None = None,
    recipient_email: str | None = None,
) -> ContractNotification | None:
    existing = s.execute(
        select(ContractNotification).where(
            ContractNotification.tenant_id == tenant_id,
            ContractNotification.idempotency_key == idempotency_key,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return None
    pref = s.execute(
        select(ContractNotificationPreference).where(
            ContractNotificationPreference.tenant_id == tenant_id,
            ContractNotificationPreference.user_id == user_id,
        )
    ).scalar_one_or_none()
    notif = ContractNotification(
        tenant_id=tenant_id,
        user_id=user_id,
        contract_id=contract_id,
        kind=kind,
        title=title[:200],
        body=body[:2000],
        idempotency_key=idempotency_key[:160],
    )
    if pref is None or pref.in_app_enabled:
        s.add(notif)
        s.flush()
    if ctx is not None and recipient_email and (pref is None or pref.email_enabled):
        import logging

        from trust.platform.identity.mailer import Email

        try:
            ctx.mailer.send(Email(to=recipient_email, subject=title, body=body))
        except Exception:  # noqa: BLE001 - notification delivery failure must not break core tx
            logging.getLogger("trust.contracts").warning(
                "contract notification email failed", exc_info=True
            )
    return notif


# --------------------------------------------------------------- Authoring & Templates


def seed_predefined_templates(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.edit")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    created: list[dict[str, Any]] = []
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        existing_names = set(
            s.execute(
                select(ContractTemplate.name).where(ContractTemplate.is_system.is_(True))
            ).scalars()
        )
        for tpl in PREDEFINED_TEMPLATES:
            if tpl["name"] in existing_names:
                continue
            row = ContractTemplate(
                tenant_id=p.tenant_id,
                name=tpl["name"],
                contract_type=tpl["contract_type"],
                description=tpl["description"],
                body_template=tpl["body_template"],
                variables_schema=tpl["variables_schema"],
                is_system=True,
                status="approved",
                created_by=p.user_id,
                approved_by=p.user_id,
                approved_at=now_utc(),
            )
            s.add(row)
            s.flush()
            audit_event(s, p, "contract.template_seeded", "contract_template", row.id)
            created.append(
                {"id": str(row.id), "name": row.name, "contract_type": row.contract_type}
            )
    return created


def render_preview(
    ctx: PlatformContext,
    p: Principal,
    template_id: uuid.UUID,
    variables: dict[str, str],
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        tpl = s.get(ContractTemplate, template_id)
        if tpl is None:
            raise NotFound("contract template not found")
        rendered = render_template(tpl.body_template, variables)
        issues = validate_contract_document(rendered, contract_type=tpl.contract_type)
        return {"rendered_text": rendered, "validation_issues": issues}


def autosave_version(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    body_text: str,
    rich_html: str | None = None,
    summary: str | None = None,
    expected_content_sha256: str | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if is_external(p):
        raise Forbidden("external users cannot edit contracts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status not in (EDITABLE_STATUSES | {"renewing"}) or c.current_version_id is None:
            raise InvalidTransition("only editable contracts can be autosaved")
        v = s.get(ContractVersion, c.current_version_id)
        if v is None or v.frozen:
            raise InvalidTransition("frozen version cannot be autosaved", code="VERSION_FROZEN")
        current_sha = hashlib.sha256(v.body_text.encode("utf-8")).hexdigest()
        if expected_content_sha256 is not None and expected_content_sha256 != current_sha:
            raise Conflict(
                "document was modified by another collaborator; refresh before saving",
                code="CONCURRENT_EDIT_CONFLICT",
            )
        v.body_text = body_text[:200_000]
        if rich_html is not None:
            v.rich_html = sanitize_rich_html(rich_html)
        if summary is not None:
            v.summary = summary.strip()[:2000] or None
        v.is_autosave = True
        new_sha = hashlib.sha256(v.body_text.encode("utf-8")).hexdigest()
        issues = validate_contract_document(v.body_text, contract_type=c.contract_type)
        audit_event(s, p, "contract.version_autosaved", "contract_version", v.id)
        return {
            "id": str(v.id),
            "version_no": v.version_no,
            "body_text": v.body_text,
            "rich_html": v.rich_html,
            "is_autosave": v.is_autosave,
            "content_sha256": new_sha,
            "validation_issues": issues,
        }


def restore_version(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    version_no: int,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if is_external(p):
        raise Forbidden("external users cannot restore versions")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status not in (EDITABLE_STATUSES | {"renewing"}):
            raise InvalidTransition("cannot restore version in current status")
        src = s.execute(
            select(ContractVersion).where(
                ContractVersion.contract_id == c.id,
                ContractVersion.version_no == version_no,
            )
        ).scalar_one_or_none()
        if src is None:
            raise NotFound("source version not found")
        next_no = c.current_version_no + 1
        restored = ContractVersion(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            version_no=next_no,
            body_text=src.body_text,
            rich_html=sanitize_rich_html(src.rich_html) if src.rich_html is not None else None,
            summary=f"Restored from v{version_no}",
            restored_from_version_id=src.id,
            created_by=p.user_id,
        )
        s.add(restored)
        s.flush()
        c.current_version_id = restored.id
        c.current_version_no = next_no
        audit_event(
            s,
            p,
            "contract.version_restored",
            "contract_version",
            restored.id,
            {"from_version": version_no, "to_version": next_no},
        )
        return {
            "id": str(restored.id),
            "version_no": restored.version_no,
            "restored_from_version_id": str(src.id),
            "body_text": restored.body_text,
            "rich_html": restored.rich_html,
        }


def import_docx_to_version(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    filename: str | None,
    data: bytes,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if is_external(p):
        raise Forbidden("external users cannot import documents")
    ctype = validate_contract_upload(data, ctx.settings.max_upload_bytes)
    if ctype != DOCX_MIME:
        raise ValidationFailed("please upload a valid .docx Word document")
    extracted = extract_docx_text(data)
    if not extracted.strip():
        raise ValidationFailed("DOCX file contained no extractable text")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status not in (EDITABLE_STATUSES | {"renewing"}):
            raise InvalidTransition("contract is not editable")
        next_no = c.current_version_no + 1
        ver = ContractVersion(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            version_no=next_no,
            body_text=extracted,
            summary=f"Imported from {safe_filename(filename)}",
            created_by=p.user_id,
        )
        s.add(ver)
        s.flush()
        c.current_version_id = ver.id
        c.current_version_no = next_no
        audit_event(s, p, "contract.docx_imported", "contract_version", ver.id)
        return {
            "id": str(ver.id),
            "version_no": ver.version_no,
            "body_text": ver.body_text,
            "summary": ver.summary,
        }


def export_contract_document(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    fmt: str,
    version_no: int | None = None,
) -> tuple[bytes, str, str]:
    check_perm(ctx, p, "contract.read")
    if fmt not in ("docx", "pdf"):
        raise ValidationFailed("export format must be 'docx' or 'pdf'")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        target_no = version_no or c.current_version_no
        v = s.execute(
            select(ContractVersion).where(
                ContractVersion.contract_id == c.id,
                ContractVersion.version_no == target_no,
            )
        ).scalar_one_or_none()
        if v is None:
            raise NotFound("contract version not found")
        meta = {
            "Type": c.contract_type,
            "Status": c.status,
            "Version": f"v{v.version_no}",
            "Value": f"{c.value_amount} {c.value_currency or ''}".strip()
            if c.value_amount
            else None,
            "Term": f"{c.start_on} to {c.end_on}" if c.start_on or c.end_on else None,
        }
        audit_event(s, p, "contract.document_exported", "contract_version", v.id, {"format": fmt})
        safe_title = safe_filename(c.title).replace(" ", "_")[:60]
        if fmt == "docx":
            return (
                build_docx_bytes(c.title, v.body_text, meta),
                f"{safe_title}_v{v.version_no}.docx",
                DOCX_MIME,
            )
        lines = [f"{k}: {val}" for k, val in meta.items() if val] + ["", *v.body_text.splitlines()]
        return (
            build_pdf_bytes(c.title, lines),
            f"{safe_title}_v{v.version_no}.pdf",
            "application/pdf",
        )


# --------------------------------------------------------------- Collaboration & Redlining


def list_collaborators(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        rows = s.execute(
            select(ContractCollaborator).where(ContractCollaborator.contract_id == contract_id)
        ).scalars()
        return [
            {
                "id": str(r.id),
                "user_id": str(r.user_id),
                "role": r.role,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]


def assign_collaborator(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    role: str,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if role not in ("owner", "editor", "reviewer", "fill_fields", "viewer"):
        raise ValidationFailed("invalid collaborator role")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        mem = s.execute(
            select(Membership).where(Membership.user_id == user_id, Membership.status == "active")
        ).scalar_one_or_none()
        if mem is None:
            raise ValidationFailed("collaborator must be an active tenant member")
        existing = s.execute(
            select(ContractCollaborator).where(
                ContractCollaborator.contract_id == c.id,
                ContractCollaborator.user_id == user_id,
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = ContractCollaborator(
                tenant_id=p.tenant_id,
                contract_id=c.id,
                user_id=user_id,
                role=role,
                assigned_by=p.user_id,
            )
            s.add(existing)
        else:
            existing.role = role
        s.flush()
        audit_event(
            s,
            p,
            "contract.collaborator_assigned",
            "contract_collaborator",
            existing.id,
            {"user_id": str(user_id), "role": role},
        )
        return {"id": str(existing.id), "user_id": str(user_id), "role": role}


def update_custom_fields(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    custom_fields: dict[str, Any],
) -> dict[str, Any]:
    """Allow users with `contract.edit` OR `fill_fields` collaborator role to update dynamic fields."""
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        require_mutable(c, "custom fields")
        if "contract.edit" not in p.permissions:
            collab = s.execute(
                select(ContractCollaborator).where(
                    ContractCollaborator.contract_id == c.id,
                    ContractCollaborator.user_id == p.user_id,
                    ContractCollaborator.role.in_(("owner", "editor", "fill_fields")),
                )
            ).scalar_one_or_none()
            if collab is None:
                check_perm(ctx, p, "contract.edit")
        merged = dict(c.custom_fields or {})
        merged.update(custom_fields)
        c.custom_fields = merged
        audit_event(s, p, "contract.custom_fields_updated", "contract", c.id)
        return {"id": str(c.id), "custom_fields": c.custom_fields}


def list_redlines(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        rows = s.execute(
            select(ContractRedline)
            .where(ContractRedline.contract_id == contract_id)
            .order_by(ContractRedline.created_at.desc())
        ).scalars()
        return [_redline_view(r) for r in rows]


def _redline_view(r: ContractRedline) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "contract_id": str(r.contract_id),
        "contract_version_id": str(r.contract_version_id),
        "section_label": r.section_label,
        "original_text": r.original_text,
        "proposed_text": r.proposed_text,
        "rationale": r.rationale,
        "status": r.status,
        "is_external": r.is_external,
        "external_author_label": r.external_author_label,
        "created_at": r.created_at.isoformat(),
    }


def create_redline(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    section_label: str,
    original_text: str,
    proposed_text: str,
    rationale: str | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if not proposed_text.strip():
        raise ValidationFailed("proposed_text is required")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        require_mutable(c, "redlines")
        if c.current_version_id is None:
            raise ValidationFailed("contract has no active version")
        rl = ContractRedline(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            contract_version_id=c.current_version_id,
            author_id=p.user_id,
            section_label=section_label.strip()[:120] or "Body",
            original_text=original_text,
            proposed_text=proposed_text,
            rationale=rationale.strip()[:1000] if rationale else None,
        )
        s.add(rl)
        s.flush()
        audit_event(s, p, "contract.redline_created", "contract_redline", rl.id)
        return _redline_view(rl)


def decide_redline(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    redline_id: uuid.UUID,
    decision: str,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if decision not in ("accept", "reject"):
        raise ValidationFailed("decision must be 'accept' or 'reject'")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        rl = s.get(ContractRedline, redline_id)
        if rl is None or rl.contract_id != c.id:
            raise NotFound("redline not found")
        require_mutable(c, "redlines")
        if rl.status != "pending":
            raise Conflict("redline has already been decided")
        rl.status = "accepted" if decision == "accept" else "rejected"
        rl.decided_by = p.user_id
        rl.decided_at = now_utc()
        if decision == "accept" and c.current_version_id is not None:
            ver = s.get(ContractVersion, c.current_version_id)
            if ver is not None and not ver.frozen:
                if rl.original_text and rl.original_text in ver.body_text:
                    ver.body_text = ver.body_text.replace(rl.original_text, rl.proposed_text, 1)
                else:
                    ver.body_text = f"{ver.body_text}\n\n{rl.proposed_text}".strip()
        audit_event(s, p, f"contract.redline_{rl.status}", "contract_redline", rl.id)
        return _redline_view(rl)


def list_activity_history(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        rows = s.execute(
            select(AuditEvent)
            .where(
                AuditEvent.tenant_id == p.tenant_id,
                AuditEvent.resource_id == contract_id,
            )
            .order_by(AuditEvent.occurred_at.desc())
            .limit(100)
        ).scalars()
        return [
            {
                "id": str(ev.id),
                "action": ev.action,
                "outcome": ev.outcome,
                "actor_id": str(ev.actor_id) if ev.actor_id else None,
                "metadata": ev.event_metadata or {},
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev in rows
        ]


# --------------------------------------------------------------- External Counterparty Sharing & Negotiation


def create_share_link(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    recipient_email: str,
    recipient_name: str,
    permission: str = "comment",
    expires_in_days: int = 7,
    password: str | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if is_external(p):
        raise Forbidden("external users cannot create share links")
    if permission not in ("view", "comment", "redline"):
        raise ValidationFailed("permission must be view, comment, or redline")
    if expires_in_days < 1 or expires_in_days > 90:
        raise ValidationFailed("expires_in_days must be between 1 and 90")
    raw_token = f"{p.tenant_id.hex}.{secrets.token_urlsafe(32)}"
    pw_hash = hash_password(password) if password and password.strip() else None
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        link = ContractShareLink(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            token_hash=_sha256_token(raw_token),
            recipient_email=recipient_email.strip().lower(),
            recipient_name=recipient_name.strip()[:200],
            permission=permission,
            password_hash=pw_hash,
            expires_at=now_utc() + timedelta(days=expires_in_days),
            created_by=p.user_id,
        )
        s.add(link)
        s.flush()
        audit_event(
            s,
            p,
            "contract.share_link_created",
            "contract_share_link",
            link.id,
            {"permission": permission, "password_protected": pw_hash is not None},
        )
        return {
            "id": str(link.id),
            "share_token": raw_token,
            "recipient_email": link.recipient_email,
            "recipient_name": link.recipient_name,
            "permission": link.permission,
            "password_protected": pw_hash is not None,
            "expires_at": link.expires_at.isoformat(),
        }


def list_share_links(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        rows = s.execute(
            select(ContractShareLink)
            .where(ContractShareLink.contract_id == contract_id)
            .order_by(ContractShareLink.created_at.desc())
        ).scalars()
        return [
            {
                "id": str(r.id),
                "recipient_email": r.recipient_email,
                "recipient_name": r.recipient_name,
                "permission": r.permission,
                "password_protected": r.password_hash is not None,
                "expires_at": r.expires_at.isoformat(),
                "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
                "access_count": r.access_count,
                "last_accessed_at": r.last_accessed_at.isoformat() if r.last_accessed_at else None,
            }
            for r in rows
        ]


def revoke_share_link(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID, link_id: uuid.UUID
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        link = s.get(ContractShareLink, link_id)
        if link is None or link.contract_id != contract_id:
            raise NotFound("share link not found")
        link.revoked_at = now_utc()
        audit_event(s, p, "contract.share_link_revoked", "contract_share_link", link.id)
        return {"id": str(link.id), "revoked_at": link.revoked_at.isoformat()}


def _resolve_share_link(
    s: Session, raw_token: str, password: str | None
) -> tuple[ContractShareLink, Contract]:
    token_hash = _sha256_token(raw_token)
    link = s.execute(
        select(ContractShareLink).where(ContractShareLink.token_hash == token_hash)
    ).scalar_one_or_none()
    if link is None or link.revoked_at is not None or link.expires_at <= now_utc():
        raise Unauthenticated("share link is invalid, revoked, or expired")
    if link.password_hash is not None and (
        not password or not verify_password(link.password_hash, password)
    ):
        raise Unauthenticated("share link password is required or invalid")
    c = s.get(Contract, link.contract_id)
    if c is None:
        raise NotFound("contract not found")
    return link, c


def _tenant_from_share_token(raw_token: str) -> uuid.UUID:
    if "." not in raw_token:
        raise Unauthenticated("share link is invalid, revoked, or expired")
    try:
        return uuid.UUID(raw_token.split(".", 1)[0])
    except ValueError as exc:
        raise Unauthenticated("share link is invalid, revoked, or expired") from exc


def access_shared_contract(
    ctx: PlatformContext, raw_token: str, password: str | None = None
) -> dict[str, Any]:
    tenant_id = _tenant_from_share_token(raw_token)
    with tenant_session(tenant_id, ctx.engine, None) as s:
        link, c = _resolve_share_link(s, raw_token, password)
        link.access_count += 1
        link.last_accessed_at = now_utc()
        ver = s.get(ContractVersion, c.current_version_id) if c.current_version_id else None
        comments = list(
            s.execute(
                select(ContractComment)
                .where(ContractComment.contract_id == c.id, ContractComment.is_external.is_(True))
                .order_by(ContractComment.created_at)
            ).scalars()
        )
        redlines = list(
            s.execute(
                select(ContractRedline)
                .where(ContractRedline.contract_id == c.id, ContractRedline.is_external.is_(True))
                .order_by(ContractRedline.created_at.desc())
            ).scalars()
        )
        record_tenant_event(
            s,
            tenant_id=tenant_id,
            actor_id=None,
            action="contract.external_share_accessed",
            resource_kind="contract",
            resource_id=c.id,
            outcome="success",
            correlation_id="external-share",
            metadata={"share_link_id": str(link.id), "recipient": link.recipient_email},
        )
        return {
            "contract_id": str(c.id),
            "title": c.title,
            "status": c.status,
            "permission": link.permission,
            "recipient_name": link.recipient_name,
            "version_no": c.current_version_no,
            "body_text": ver.body_text if ver else "",
            "comments": [
                {
                    "id": str(cm.id),
                    "body": cm.body,
                    "is_external": True,
                    "author_label": cm.external_author_label or "Counterparty",
                    "created_at": cm.created_at.isoformat(),
                }
                for cm in comments
            ],
            "redlines": [_redline_view(r) for r in redlines],
        }


def external_share_comment(
    ctx: PlatformContext, raw_token: str, body: str, password: str | None = None
) -> dict[str, Any]:
    if not body.strip():
        raise ValidationFailed("comment body is required")
    tenant_id = _tenant_from_share_token(raw_token)
    with tenant_session(tenant_id, ctx.engine, None) as s:
        link, c = _resolve_share_link(s, raw_token, password)
        if link.permission not in ("comment", "redline"):
            raise Forbidden("share link is view-only")
        assert c.current_version_id is not None
        cm = ContractComment(
            tenant_id=tenant_id,
            contract_id=c.id,
            contract_version_id=c.current_version_id,
            author_id=link.created_by,
            body=body.strip()[:2000],
            is_external=True,
            external_author_label=f"{link.recipient_name} ({link.recipient_email})",
        )
        s.add(cm)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=tenant_id,
            actor_id=None,
            action="contract.external_comment_added",
            resource_kind="contract_comment",
            resource_id=cm.id,
            outcome="success",
            correlation_id="external-share",
            metadata={"share_link_id": str(link.id), "recipient": link.recipient_email},
        )
        return {
            "id": str(cm.id),
            "body": cm.body,
            "is_external": True,
            "author_label": cm.external_author_label,
        }


def external_share_redline(
    ctx: PlatformContext,
    raw_token: str,
    *,
    section_label: str,
    original_text: str,
    proposed_text: str,
    rationale: str | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    if not proposed_text.strip():
        raise ValidationFailed("proposed_text is required")
    tenant_id = _tenant_from_share_token(raw_token)
    with tenant_session(tenant_id, ctx.engine, None) as s:
        link, c = _resolve_share_link(s, raw_token, password)
        if link.permission != "redline":
            raise Forbidden("share link does not allow redlining")
        require_mutable(c, "redlines")
        assert c.current_version_id is not None
        rl = ContractRedline(
            tenant_id=tenant_id,
            contract_id=c.id,
            contract_version_id=c.current_version_id,
            author_id=None,
            is_external=True,
            external_author_label=f"{link.recipient_name} ({link.recipient_email})",
            section_label=section_label.strip()[:120] or "Body",
            original_text=original_text,
            proposed_text=proposed_text,
            rationale=rationale.strip()[:1000] if rationale else None,
        )
        s.add(rl)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=tenant_id,
            actor_id=None,
            action="contract.external_redline_created",
            resource_kind="contract_redline",
            resource_id=rl.id,
            outcome="success",
            correlation_id="external-share",
            metadata={"share_link_id": str(link.id), "recipient": link.recipient_email},
        )
        return _redline_view(rl)


# --------------------------------------------------------------- Approvals Delegation & Reminders


class _DelegationDenied(Exception):
    """Internal marker so the denial is audited *after* the failing transaction is released."""

    def __init__(self, stage_id: uuid.UUID, required_role: str) -> None:
        super().__init__("delegation denied")
        self.stage_id = stage_id
        self.required_role = required_role


def delegate_approval_stage(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    stage_no: int,
    *,
    to_user_id: uuid.UUID,
    reason: str | None = None,
) -> dict[str, Any]:
    try:
        return _delegate_approval_stage(
            ctx, p, contract_id, stage_no, to_user_id=to_user_id, reason=reason
        )
    except _DelegationDenied as denied:
        # Own transaction, opened only now that the failed one has rolled back and released its
        # connection (never nest two sessions: that can exhaust the pool).
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                action="contract.approval_delegation_denied",
                resource_kind="contract_approval",
                resource_id=denied.stage_id,
                outcome="denied",
                correlation_id=p.correlation_id,
                metadata={"stage_no": stage_no, "required_role": denied.required_role},
            )
        raise Forbidden(
            f"delegating this stage requires role {denied.required_role}",
            required_role=denied.required_role,
        ) from None


def _delegate_approval_stage(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    stage_no: int,
    *,
    to_user_id: uuid.UUID,
    reason: str | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.approve")
    if p.kind != "human":
        raise Forbidden("approval delegation requires a human principal")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status != "pending_approval" or c.current_version_id is None:
            raise InvalidTransition("contract is not pending approval")
        stage = s.execute(
            select(ContractApproval).where(
                ContractApproval.contract_version_id == c.current_version_id,
                ContractApproval.stage_no == stage_no,
            )
        ).scalar_one_or_none()
        if stage is None or stage.status != "pending":
            raise NotFound("pending approval stage not found")

        # Same authority as deciding the stage (service.approve_stage): the stage's required role,
        # tenant_admin, or the user it is currently delegated to. `contract.approve` alone is not
        # enough to hand over another role's stage.
        roles = caller_roles(s, p.membership_id)
        if (
            stage.delegated_to_user_id != p.user_id
            and stage.required_role not in roles
            and "tenant_admin" not in roles
        ):
            raise _DelegationDenied(stage.id, stage.required_role)

        if to_user_id == p.user_id:
            raise ValidationFailed("cannot delegate an approval stage to yourself")
        mem = s.execute(
            select(Membership).where(
                Membership.tenant_id == p.tenant_id,
                Membership.user_id == to_user_id,
                Membership.status == "active",
                Membership.user_kind == "internal",
            )
        ).scalar_one_or_none()
        user = s.get(AppUser, to_user_id)
        if mem is None or user is None or user.status != "active":
            raise ValidationFailed("delegate must be an active internal member")
        delegate_perms = set(
            s.execute(
                select(RolePermission.permission_key)
                .join(MembershipRole, MembershipRole.role_id == RolePermission.role_id)
                .where(MembershipRole.membership_id == mem.id)
            )
            .scalars()
            .all()
        )
        if "contract.approve" not in delegate_perms:
            raise ValidationFailed("delegate must hold the contract.approve permission")
        previous_delegate = stage.delegated_to_user_id
        stage.delegated_to_user_id = to_user_id
        stage.delegated_by_user_id = p.user_id
        stage.delegated_at = now_utc()
        if reason:
            stage.comment = f"Delegated: {reason.strip()[:900]}"
        _create_notification(
            s,
            tenant_id=p.tenant_id,
            user_id=to_user_id,
            contract_id=c.id,
            kind="approval.delegated",
            title=f"Approval delegated: {c.title}",
            body=f"Stage {stage.stage_name} has been delegated to you.",
            idempotency_key=f"deleg-{stage.id}-{to_user_id}",
            ctx=ctx,
            recipient_email=user.email,
        )
        audit_event(
            s,
            p,
            "contract.approval_delegated",
            "contract_approval",
            stage.id,
            {
                "to_user_id": str(to_user_id),
                "stage_no": stage_no,
                "previous_delegate": str(previous_delegate) if previous_delegate else None,
                "required_role": stage.required_role,
                "has_reason": bool(reason and reason.strip()),
            },
        )
        return {
            "id": str(stage.id),
            "stage_no": stage.stage_no,
            "delegated_to_user_id": str(to_user_id),
        }


# --------------------------------------------------------------- Lifecycle Extensions, Letters, Calendar, Analytics


def extend_contract(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    extension_days: int,
    reason: str | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if extension_days < 1 or extension_days > 3650:
        raise ValidationFailed("extension_days must be between 1 and 3650")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status not in ("executed", "renewing"):
            raise InvalidTransition("only executed or renewing contracts can be extended")
        base_end = c.end_on or date.today()
        c.end_on = base_end + timedelta(days=extension_days)
        c.extension_days = (c.extension_days or 0) + extension_days
        c.status_reason = reason.strip()[:1000] if reason else c.status_reason
        audit_event(
            s,
            p,
            "contract.extended",
            "contract",
            c.id,
            {"extension_days": extension_days, "new_end_on": c.end_on.isoformat()},
        )
        emit_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "contract.extended",
            {"contract_id": str(c.id), "new_end_on": c.end_on.isoformat()},
        )
        return {"id": str(c.id), "end_on": c.end_on.isoformat(), "extension_days": c.extension_days}


def generate_lifecycle_letter(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    kind: str,
    fmt: str = "pdf",
    reason: str = "",
) -> tuple[bytes, str, str]:
    check_perm(ctx, p, "contract.read")
    if kind not in ("amendment", "renewal", "termination"):
        raise ValidationFailed("letter kind must be amendment, renewal, or termination")
    if fmt not in ("pdf", "docx"):
        raise ValidationFailed("format must be pdf or docx")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        title = f"Contract {kind.title()} Letter - {c.title}"
        lines = [
            f"Date: {date.today().isoformat()}",
            f"Contract ID: {c.id}",
            f"Contract Title: {c.title}",
            f"Contract Type: {c.contract_type}",
            f"Current Status: {c.status}",
            f"Term: {c.start_on or 'N/A'} to {c.end_on or 'N/A'}",
            "",
            f"Notice of Contract {kind.title()}:",
            reason.strip() or f"Formal {kind} notice issued under the terms of {c.title}.",
        ]
        audit_event(
            s, p, "contract.letter_generated", "contract", c.id, {"kind": kind, "format": fmt}
        )
        safe = safe_filename(c.title).replace(" ", "_")[:40]
        if fmt == "docx":
            return (
                build_docx_bytes(title, "\n".join(lines)),
                f"{safe}_{kind}_letter.docx",
                DOCX_MIME,
            )
        return build_pdf_bytes(title, lines), f"{safe}_{kind}_letter.pdf", "application/pdf"


def upload_obligation_evidence(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    obligation_id: uuid.UUID,
    filename: str | None,
    data: bytes,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    ctype = validate_contract_upload(data, ctx.settings.max_upload_bytes)
    verdict = (scanner_for(ctx.settings) if ctx.settings.env == "production" else SCANNER).scan(
        data, ctype
    )
    if not verdict.clean:
        raise ValidationFailed(f"evidence rejected by scanner: {verdict.detail}")
    name = safe_filename(filename)
    sha = hashlib.sha256(data).hexdigest()
    key = tenant_key(p.tenant_id, f"obligation-{obligation_id}-{sha[:12]}")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        ob = s.get(ContractObligation, obligation_id)
        if ob is None or ob.contract_id != contract_id:
            raise NotFound("obligation not found")
        ctx.objects.put(ctx.objects.released, key, data)
        ob.evidence_storage_key = key
        ob.evidence_filename = name
        ob.evidence_sha256 = sha
        audit_event(s, p, "contract.obligation_evidence_uploaded", "contract_obligation", ob.id)
        return {
            "id": str(ob.id),
            "evidence_filename": ob.evidence_filename,
            "evidence_sha256": ob.evidence_sha256,
        }


def get_calendar_events(
    ctx: PlatformContext,
    p: Principal,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    start = from_date or (date.today() - timedelta(days=30))
    end = to_date or (date.today() + timedelta(days=180))
    events: list[dict[str, Any]] = []
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        contracts = list(s.execute(select(Contract)).scalars())
        title_by_id = {c.id: c.title for c in contracts}
        for c in contracts:
            if c.end_on and start <= c.end_on <= end:
                events.append(
                    {
                        "kind": "expiration",
                        "date": c.end_on.isoformat(),
                        "contract_id": str(c.id),
                        "title": f"Expires: {c.title}",
                        "status": c.status,
                    }
                )
            if c.renewal_on and start <= c.renewal_on <= end:
                events.append(
                    {
                        "kind": "renewal",
                        "date": c.renewal_on.isoformat(),
                        "contract_id": str(c.id),
                        "title": f"Renewal: {c.title}",
                        "status": c.status,
                    }
                )
        obs = s.execute(
            select(ContractObligation).where(
                ContractObligation.due_on >= start,
                ContractObligation.due_on <= end,
            )
        ).scalars()
        for ob in obs:
            events.append(
                {
                    "kind": "obligation",
                    "date": ob.due_on.isoformat(),
                    "contract_id": str(ob.contract_id),
                    "title": f"Obligation ({title_by_id.get(ob.contract_id, '')}): {ob.title}",
                    "status": ob.status,
                }
            )
    events.sort(key=lambda e: e["date"])
    return events


def get_analytics(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        contracts = list(s.execute(select(Contract)).scalars())
        obligations = list(s.execute(select(ContractObligation)).scalars())
        clauses = list(s.execute(select(ContractClause)).scalars())
        audits = list(
            s.execute(
                select(AuditEvent)
                .where(
                    AuditEvent.tenant_id == p.tenant_id,
                    AuditEvent.action.like("contract.%"),
                )
                .order_by(AuditEvent.occurred_at.desc())
                .limit(200)
            ).scalars()
        )

        by_status: dict[str, int] = {}
        value_by_currency: dict[str, float] = {}
        by_vendor: dict[str, dict[str, Any]] = {}
        est_delta = Decimal("0")
        act_delta = Decimal("0")
        renewed_or_renewing = 0
        for c in contracts:
            by_status[c.status] = by_status.get(c.status, 0) + 1
            if c.value_amount is not None:
                cur = c.value_currency or "INR"
                value_by_currency[cur] = value_by_currency.get(cur, 0.0) + float(c.value_amount)
            if c.estimated_value_delta is not None:
                est_delta += c.estimated_value_delta
            if c.actual_value_delta is not None:
                act_delta += c.actual_value_delta
            if c.relationship_kind == "renewal" or c.status == "renewing":
                renewed_or_renewing += 1
            vid = str(c.vendor_id)
            ventry = by_vendor.setdefault(vid, {"vendor_id": vid, "count": 0, "total_value": 0.0})
            ventry["count"] += 1
            if c.value_amount is not None:
                ventry["total_value"] += float(c.value_amount)

        today = date.today()
        ob_summary = {"open": 0, "overdue": 0, "completed": 0, "recurring": 0}
        for ob in obligations:
            if ob.status == "completed":
                ob_summary["completed"] += 1
            elif ob.status == "open":
                ob_summary["open"] += 1
                if ob.due_on < today:
                    ob_summary["overdue"] += 1
            if ob.recurrence != "once":
                ob_summary["recurring"] += 1

        clause_counts: dict[str, int] = {}
        for cl in clauses:
            clause_counts[cl.clause_type] = clause_counts.get(cl.clause_type, 0) + 1

        user_activity: dict[str, int] = {}
        for ev in audits:
            actor = str(ev.actor_id) if ev.actor_id else "system"
            user_activity[actor] = user_activity.get(actor, 0) + 1

        return {
            "total_contracts": len(contracts),
            "by_status": by_status,
            "value_by_currency": value_by_currency,
            "renewal_count": renewed_or_renewing,
            "gain_loss": {
                "estimated_value_delta": float(est_delta),
                "actual_value_delta": float(act_delta),
            },
            "obligations": ob_summary,
            "clauses_by_type": clause_counts,
            "counterparties": list(by_vendor.values()),
            "user_activity": user_activity,
        }


def export_report(
    ctx: PlatformContext,
    p: Principal,
    *,
    report_kind: str,
    fmt: str = "csv",
) -> tuple[bytes, str, str]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    if fmt not in ("csv", "pdf"):
        raise ValidationFailed("format must be csv or pdf")
    if report_kind not in ("contracts", "obligations", "clauses", "counterparties", "activity"):
        raise ValidationFailed("invalid report kind")

    headers: list[str]
    rows: list[list[str]] = []
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        if report_kind == "contracts":
            headers = ["ID", "Title", "Type", "Status", "Value", "Start", "End"]
            for c in s.execute(select(Contract)).scalars():
                rows.append(
                    [
                        str(c.id),
                        c.title,
                        c.contract_type,
                        c.status,
                        f"{c.value_amount or ''} {c.value_currency or ''}".strip(),
                        str(c.start_on or ""),
                        str(c.end_on or ""),
                    ]
                )
        elif report_kind == "obligations":
            headers = ["ID", "Contract ID", "Title", "Due On", "Recurrence", "Status"]
            for ob in s.execute(select(ContractObligation)).scalars():
                rows.append(
                    [
                        str(ob.id),
                        str(ob.contract_id),
                        ob.title,
                        ob.due_on.isoformat(),
                        ob.recurrence,
                        ob.status,
                    ]
                )
        elif report_kind == "clauses":
            headers = ["Clause Type", "Title", "Source", "Status"]
            for cl in s.execute(select(ContractClause)).scalars():
                rows.append([cl.clause_type, cl.title, cl.source, cl.status])
        elif report_kind == "counterparties":
            analytics = get_analytics(ctx, p)
            headers = ["Vendor ID", "Contract Count", "Total Value"]
            for cp in analytics["counterparties"]:
                rows.append([cp["vendor_id"], str(cp["count"]), str(cp["total_value"])])
        else:
            headers = ["Occurred At", "Action", "Outcome", "Actor ID"]
            for ev in s.execute(
                select(AuditEvent)
                .where(AuditEvent.tenant_id == p.tenant_id, AuditEvent.action.like("contract.%"))
                .order_by(AuditEvent.occurred_at.desc())
                .limit(200)
            ).scalars():
                rows.append(
                    [
                        ev.occurred_at.isoformat(),
                        ev.action,
                        ev.outcome,
                        str(ev.actor_id or "system"),
                    ]
                )

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        writer.writerows(rows)
        return buf.getvalue().encode("utf-8"), f"contracts_{report_kind}.csv", "text/csv"

    pdf_lines = [" | ".join(headers), "-" * 72] + [" | ".join(r) for r in rows]
    return (
        build_pdf_bytes(f"Rooman Trust - {report_kind.title()} Report", pdf_lines),
        f"contracts_{report_kind}.pdf",
        "application/pdf",
    )


# --------------------------------------------------------------- Notifications & Scheduled Sweep


def list_notifications(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.execute(
            select(ContractNotification)
            .where(ContractNotification.user_id == p.user_id)
            .order_by(ContractNotification.created_at.desc())
            .limit(50)
        ).scalars()
        return [
            {
                "id": str(r.id),
                "contract_id": str(r.contract_id) if r.contract_id else None,
                "kind": r.kind,
                "title": r.title,
                "body": r.body,
                "read_at": r.read_at.isoformat() if r.read_at else None,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]


def mark_notification_read(
    ctx: PlatformContext, p: Principal, notification_id: uuid.UUID
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        n = s.get(ContractNotification, notification_id)
        if n is None or n.user_id != p.user_id:
            raise NotFound("notification not found")
        n.read_at = now_utc()
        return {"id": str(n.id), "read_at": n.read_at.isoformat()}


def get_or_update_preferences(
    ctx: PlatformContext,
    p: Principal,
    *,
    email_enabled: bool | None = None,
    in_app_enabled: bool | None = None,
    renewal_days_before: int | None = None,
    obligation_days_before: int | None = None,
    approval_reminders: bool | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        pref = s.execute(
            select(ContractNotificationPreference).where(
                ContractNotificationPreference.user_id == p.user_id
            )
        ).scalar_one_or_none()
        if pref is None:
            pref = ContractNotificationPreference(tenant_id=p.tenant_id, user_id=p.user_id)
            s.add(pref)
            s.flush()
        if email_enabled is not None:
            pref.email_enabled = email_enabled
        if in_app_enabled is not None:
            pref.in_app_enabled = in_app_enabled
        if renewal_days_before is not None:
            pref.renewal_days_before = max(1, min(365, renewal_days_before))
        if obligation_days_before is not None:
            pref.obligation_days_before = max(1, min(180, obligation_days_before))
        if approval_reminders is not None:
            pref.approval_reminders = approval_reminders
        return {
            "email_enabled": pref.email_enabled,
            "in_app_enabled": pref.in_app_enabled,
            "renewal_days_before": pref.renewal_days_before,
            "obligation_days_before": pref.obligation_days_before,
            "approval_reminders": pref.approval_reminders,
        }


def run_scheduled_contract_sweeps(
    ctx: PlatformContext, tenant_id: uuid.UUID, *, as_of: date | None = None
) -> dict[str, int]:
    """Idempotent worker sweep for auto-renewals, expirations, renewal alerts, and overdue obligations."""
    today = as_of or date.today()
    counts = {"auto_renewed": 0, "expired": 0, "renewal_alerts": 0, "obligation_alerts": 0}
    with tenant_session(tenant_id, ctx.engine, None) as s:
        contracts = list(s.execute(select(Contract)).scalars())
        for c in contracts:
            owner = s.get(AppUser, c.owner_id)
            if c.status == "executed" and c.end_on is not None and c.end_on <= today:
                if c.auto_renew:
                    term = c.auto_renew_term_days or 365
                    c.end_on = c.end_on + timedelta(days=term)
                    c.renewal_on = c.end_on - timedelta(days=c.notice_days or 30)
                    counts["auto_renewed"] += 1
                    _create_notification(
                        s,
                        tenant_id=tenant_id,
                        user_id=c.owner_id,
                        contract_id=c.id,
                        kind="contract.auto_renewed",
                        title=f"Auto-renewed: {c.title}",
                        body=f"Contract auto-renewed through {c.end_on.isoformat()}.",
                        idempotency_key=f"autorenew-{c.id}-{c.end_on.isoformat()}",
                        ctx=ctx,
                        recipient_email=owner.email if owner else None,
                    )
                else:
                    c.status = "expired"
                    counts["expired"] += 1
                    _create_notification(
                        s,
                        tenant_id=tenant_id,
                        user_id=c.owner_id,
                        contract_id=c.id,
                        kind="contract.expired",
                        title=f"Expired: {c.title}",
                        body=f"Contract expired on {c.end_on.isoformat()}.",
                        idempotency_key=f"expired-{c.id}-{today.isoformat()}",
                        ctx=ctx,
                        recipient_email=owner.email if owner else None,
                    )
            elif c.status == "executed" and c.renewal_on is not None and c.renewal_on <= today:
                n = _create_notification(
                    s,
                    tenant_id=tenant_id,
                    user_id=c.owner_id,
                    contract_id=c.id,
                    kind="contract.renewal_due",
                    title=f"Renewal reminder: {c.title}",
                    body=f"Renewal date {c.renewal_on.isoformat()} has been reached.",
                    idempotency_key=f"renew-{c.id}-{c.renewal_on.isoformat()}",
                    ctx=ctx,
                    recipient_email=owner.email if owner else None,
                )
                if n is not None:
                    counts["renewal_alerts"] += 1

        obs = s.execute(
            select(ContractObligation).where(ContractObligation.status == "open")
        ).scalars()
        for ob in obs:
            if ob.due_on <= today + timedelta(days=7):
                owner = s.get(AppUser, ob.owner_id)
                kind = "obligation.overdue" if ob.due_on < today else "obligation.due_soon"
                n = _create_notification(
                    s,
                    tenant_id=tenant_id,
                    user_id=ob.owner_id,
                    contract_id=ob.contract_id,
                    kind=kind,
                    title=f"Obligation {'overdue' if ob.due_on < today else 'due soon'}: {ob.title}",
                    body=f"Due on {ob.due_on.isoformat()}.",
                    idempotency_key=f"{kind}-{ob.id}-{today.isoformat()}",
                    ctx=ctx,
                    recipient_email=owner.email if owner else None,
                )
                if n is not None:
                    counts["obligation_alerts"] += 1
    return counts


# --------------------------------------------------------------- Advisory AI Authoring Helpers


_SIMPLIFY_MAP: tuple[tuple[str, str], ...] = (
    ("hereinafter referred to as", "called"),
    ("indemnify and hold harmless", "compensate and protect against covered losses"),
    ("notwithstanding anything to the contrary", "even if other terms say otherwise"),
    ("in witness whereof", "agreed and signed below"),
    ("shall not be liable for any consequential", "is not responsible for indirect"),
)


def ai_draft_contract(
    ctx: PlatformContext,
    p: Principal,
    *,
    contract_type: str,
    title: str,
    key_terms: str = "",
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    matched = next(
        (t for t in PREDEFINED_TEMPLATES if t["contract_type"] == contract_type),
        PREDEFINED_TEMPLATES[1],
    )
    rendered = render_template(
        matched["body_template"],
        {
            "title": title.strip() or "Untitled Agreement",
            "start_on": date.today().isoformat(),
            "end_on": (date.today() + timedelta(days=365)).isoformat(),
            "vendor_id": "TBD",
            "value_amount": "TBD",
            "value_currency": "INR",
            "payment_days": "30",
            "governing_law": "India",
            "confidentiality_years": "3",
            "delivery_location": "TBD",
            "jurisdiction": "India",
        },
    )
    if key_terms.strip():
        rendered = f"{rendered}\nAdditional Key Terms (User-Provided):\n{key_terms.strip()}\n"
    return {
        "advisory": True,
        "method": "template-assisted-v1",
        "disclaimer": "AI-assisted draft is advisory only and requires authorized human legal review before use.",
        "draft_text": rendered,
    }


def ai_recommend_clauses(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        ver = s.get(ContractVersion, c.current_version_id) if c.current_version_id else None
        body_lower = (ver.body_text if ver else "").lower()
        required = REQUIRED_CLAUSES_BY_TYPE.get(
            c.contract_type, ("confidentiality", "termination", "liability_cap")
        )
        missing = [
            req
            for req in required
            if req.replace("_", " ") not in body_lower and req not in body_lower
        ]
        lib_items = list(
            s.execute(
                select(ClauseLibraryItem).where(ClauseLibraryItem.status == "approved")
            ).scalars()
        )
        recommendations = []
        for req in missing:
            matching_lib = [
                item
                for item in lib_items
                if item.category.lower() == req or req in item.key.lower()
            ]
            recommendations.append(
                {
                    "clause_type": req,
                    "reason": f"Recommended for {c.contract_type} because '{req}' was not detected in current text.",
                    "library_matches": [
                        {"id": str(m.id), "title": m.title, "body": m.body} for m in matching_lib
                    ],
                }
            )
    return {
        "advisory": True,
        "disclaimer": "Clause recommendations are advisory only; human approval is required to insert clauses.",
        "recommendations": recommendations,
    }


def ai_simplify_language(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID, text: str | None = None
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        ver = s.get(ContractVersion, c.current_version_id) if c.current_version_id else None
        source = (text or (ver.body_text if ver else "")).strip()
    simplified = source
    replacements: list[dict[str, str]] = []
    for legalese, plain in _SIMPLIFY_MAP:
        if legalese in simplified.lower():
            replacements.append({"original": legalese, "plain": plain})
    return {
        "advisory": True,
        "disclaimer": "Plain-language simplification is advisory only and may omit legal nuances.",
        "replacements": replacements,
        "summary": (
            f"Found {len(replacements)} complex legal phrase(s) that can be clarified."
            if replacements
            else "No common complex legal boilerplate phrases detected."
        ),
    }


def download_signed_document(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> tuple[bytes, str, str]:
    check_perm(ctx, p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        req = s.execute(
            select(SignatureRequest)
            .where(SignatureRequest.contract_id == c.id, SignatureRequest.status == "completed")
            .order_by(SignatureRequest.completed_at.desc())
        ).scalar_one_or_none()
        if req is None or not req.signed_document_key:
            raise NotFound("signed document not found")
        audit_event(s, p, "contract.signed_document_downloaded", "signature_request", req.id)
        data = ctx.objects.get(ctx.objects.released, req.signed_document_key)
    return data, f"signed-contract-{contract_id}.pdf", "application/pdf"


# --------------------------------------------------------------- Witness Attestation & Retention Purge


def attest_witness(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    witness_name: str,
    witness_email: str,
    statement: str,
) -> dict[str, Any]:
    """Record a dedicated witness attestation on the latest signature request."""
    check_perm(ctx, p, "contract.send_for_signature")
    if p.kind != "human":
        raise Forbidden("witness attestation requires a human principal")
    if not witness_name.strip() or not witness_email.strip() or not statement.strip():
        raise ValidationFailed("witness_name, witness_email, and statement are required")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status not in ("out_for_signature", "partially_signed", "executed"):
            raise InvalidTransition("witness attestation is only allowed during or after signature")
        req = s.execute(
            select(SignatureRequest)
            .where(SignatureRequest.contract_id == c.id)
            .order_by(SignatureRequest.initiated_at.desc())
        ).scalar_one_or_none()
        if req is None:
            raise NotFound("signature request not found")
        now = now_utc()
        entry = {
            "name": witness_name.strip()[:200],
            "email": witness_email.strip().lower()[:320],
            "role": "witness",
            "status": "attested",
            "signed_at": now.isoformat(),
            "statement": statement.strip()[:500],
        }
        req.signers = [*list(req.signers), entry]
        audit_event(
            s,
            p,
            "contract.witness_attested",
            "signature_request",
            req.id,
            {"witness_email": entry["email"]},
        )
        return {"signature_request_id": str(req.id), "witness": entry}


def purge_expired_contracts(
    ctx: PlatformContext,
    p: Principal,
    *,
    older_than_days: int = 365,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Contract-specific retention purge honoring legal holds and dry-run safety."""
    check_perm(ctx, p, "contract.terminate")
    if p.kind != "human":
        raise Forbidden("retention purge requires a human principal")
    if older_than_days < 1:
        raise ValidationFailed("older_than_days must be >= 1")

    from trust.shared.legal_holds import list_active_legal_holds

    cutoff = now_utc() - timedelta(days=older_than_days)
    matched = 0
    skipped_legal_hold = 0
    purged = 0

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        global_hold, held_ids, held_refs = list_active_legal_holds(s, "contracts")

        candidates = list(
            s.execute(
                select(Contract).where(
                    Contract.status.in_(("archived", "terminated", "expired")),
                )
            ).scalars()
        )
        for c in candidates:
            ref_ts = c.archived_at or c.updated_at
            if ref_ts > cutoff:
                continue
            versions = list(
                s.execute(
                    select(ContractVersion).where(ContractVersion.contract_id == c.id)
                ).scalars()
            )
            needs_purge = any(
                ver.body_text != "[PURGED UNDER RETENTION POLICY]"
                or ver.rich_html is not None
                or ver.document_status == "released"
                for ver in versions
            )
            if not needs_purge:
                continue
            matched += 1
            if global_hold or c.id in held_ids or str(c.id) in held_refs:
                skipped_legal_hold += 1
                continue
            if not dry_run:
                for ver in versions:
                    ver.body_text = "[PURGED UNDER RETENTION POLICY]"
                    ver.rich_html = None
                    if ver.document_id is not None and ver.document_status == "released":
                        key = tenant_key(p.tenant_id, f"contract-{ver.document_id}")
                        import logging

                        try:
                            ctx.objects.delete(ctx.objects.released, key)
                        except Exception:  # noqa: BLE001 - best-effort blob delete
                            logging.getLogger("trust.contracts").warning(
                                "retention blob delete failed", exc_info=True
                            )
                        ver.document_status = "none"
                purged += 1
                audit_event(
                    s,
                    p,
                    "contract.retention_purged",
                    "contract",
                    c.id,
                    {"older_than_days": older_than_days},
                )
    return {
        "dry_run": dry_run,
        "older_than_days": older_than_days,
        "matched": matched,
        "skipped_legal_hold": skipped_legal_hold,
        "purged": purged,
    }


# --------------------------------------------------------------- Negotiation Rounds


def _negotiation_round_view(r: ContractNegotiationRound) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "contract_id": str(r.contract_id),
        "round_no": r.round_no,
        "title": r.title,
        "status": r.status,
        "initiated_by": str(r.initiated_by),
        "initiated_by_label": r.initiated_by_label,
        "summary": r.summary,
        "closed_at": r.closed_at.isoformat() if r.closed_at else None,
        "closed_by": str(r.closed_by) if r.closed_by else None,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def list_negotiation_rounds(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        rows = s.execute(
            select(ContractNegotiationRound)
            .where(ContractNegotiationRound.contract_id == contract_id)
            .order_by(ContractNegotiationRound.round_no)
        ).scalars()
        return [_negotiation_round_view(r) for r in rows]


def create_negotiation_round(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    title: str,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if is_external(p):
        raise Forbidden("external users cannot create negotiation rounds")
    if not title.strip():
        raise ValidationFailed("title is required")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        require_mutable(c, "negotiation rounds")
        max_round = s.execute(
            select(func.coalesce(func.max(ContractNegotiationRound.round_no), 0)).where(
                ContractNegotiationRound.contract_id == c.id
            )
        ).scalar_one()
        nr = ContractNegotiationRound(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            round_no=int(max_round) + 1,
            title=title.strip()[:200],
            status="open",
            initiated_by=p.user_id,
            initiated_by_label=str(p.user_id),
        )
        s.add(nr)
        s.flush()
        audit_event(
            s,
            p,
            "contract.negotiation_round_created",
            "contract_negotiation_round",
            nr.id,
            {"round_no": nr.round_no},
        )
        return _negotiation_round_view(nr)


def close_negotiation_round(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    round_no: int,
    *,
    summary: str | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if is_external(p):
        raise Forbidden("external users cannot close negotiation rounds")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        require_mutable(c, "negotiation rounds")
        nr = s.execute(
            select(ContractNegotiationRound).where(
                ContractNegotiationRound.contract_id == c.id,
                ContractNegotiationRound.round_no == round_no,
            )
        ).scalar_one_or_none()
        if nr is None:
            raise NotFound("negotiation round not found")
        if nr.status != "open":
            raise Conflict("negotiation round is already closed")
        nr.status = "closed"
        nr.summary = summary.strip()[:2000] if summary else None
        nr.closed_at = now_utc()
        nr.closed_by = p.user_id
        s.flush()
        audit_event(
            s,
            p,
            "contract.negotiation_round_closed",
            "contract_negotiation_round",
            nr.id,
            {"round_no": nr.round_no},
        )
        return _negotiation_round_view(nr)
