"""Evidence Management service (Step 19 Checkpoint 4.8)."""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.events import emit_privacy_event
from trust.modules.privacy_compliance.models import (
    ComplianceControl,
    EvidenceItem,
    PrivacyRequest,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.files import (
    Scanner,
    ScanVerdict,
    safe_filename,
    scanner_for,
    validate_upload,
)
from trust.shared.storage import tenant_key

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200

VALID_EVIDENCE_TYPES: frozenset[str] = frozenset(
    {"uploaded_file", "external_reference", "system_attestation"}
)
VALID_EVIDENCE_STATUSES: frozenset[str] = frozenset(
    {"draft", "collected", "verified", "expired", "retired"}
)

log = logging.getLogger(__name__)


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _check_any_perm(
    ctx: PlatformContext, principal: Principal, permissions: tuple[str, ...]
) -> None:
    if principal.user_kind == "external":
        raise Forbidden("External users cannot access privacy compliance resources")
    for perm in permissions:
        if perm in principal.permissions:
            authorize(principal, perm)
            return
    try:
        authorize(principal, permissions[0])
    except Forbidden:
        with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=principal.tenant_id,
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="authz.denied",
                resource_kind="evidence_item",
                resource_id=None,
                outcome="denied",
                correlation_id=principal.correlation_id,
                metadata={"permission": permissions[0]},
            )
        raise


def _require_non_empty(value: Any, field_name: str, *, max_len: int | None = None) -> str:
    if not isinstance(value, str):
        raise ValidationFailed(f"{field_name} must be a non-empty string")
    trimmed = value.strip()
    if not trimmed:
        raise ValidationFailed(f"{field_name} cannot be blank")
    if max_len is not None and len(trimmed) > max_len:
        raise ValidationFailed(f"{field_name} exceeds maximum length of {max_len}")
    return trimmed


def validate_external_evidence_ref(external_ref: str, tenant_id: uuid.UUID) -> str:
    """Validate external_reference format using urlsplit; reject unsafe/cross-tenant URIs."""
    clean = _require_non_empty(external_ref, "external_ref", max_len=500)
    if any(ch.isspace() for ch in clean):
        raise ValidationFailed("external_ref must not contain whitespace")

    parsed = urlsplit(clean)
    scheme = parsed.scheme.lower()
    if scheme == "https":
        if parsed.username is not None or parsed.password is not None:
            raise ValidationFailed("https:// external_ref must not contain embedded credentials")
        if not parsed.hostname:
            raise ValidationFailed("https:// external_ref must include a valid hostname")
        return clean

    if scheme == "trust-object":
        if parsed.username is not None or parsed.password is not None:
            raise ValidationFailed("trust-object:// external_ref must not contain credentials")
        if parsed.netloc != str(tenant_id):
            raise ValidationFailed("trust-object:// external_ref must be scoped to caller tenant")
        if parsed.query or parsed.fragment:
            raise ValidationFailed(
                "trust-object:// external_ref must not contain query strings or fragments"
            )
        if (
            "\\" in parsed.path
            or "%" in parsed.path
            or not parsed.path.startswith("/")
            or len(parsed.path) <= 1
        ):
            raise ValidationFailed(
                "trust-object:// external_ref requires a valid unencoded object path"
            )
        segments = parsed.path.split("/")[1:]
        if any(seg in ("", ".", "..") for seg in segments):
            raise ValidationFailed(
                "trust-object:// external_ref contains invalid or traversal path segments"
            )
        return clean

    raise ValidationFailed("external_ref must use 'https://' or tenant-scoped 'trust-object://'")


def _verify_parents(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    control_id: uuid.UUID | None,
    privacy_request_id: uuid.UUID | None,
) -> None:
    if control_id is None and privacy_request_id is None:
        raise ValidationFailed(
            "Evidence must be associated with a control_id or privacy_request_id"
        )
    if control_id is not None:
        found = session.execute(
            select(ComplianceControl.id).where(
                ComplianceControl.tenant_id == tenant_id,
                ComplianceControl.id == control_id,
            )
        ).scalar_one_or_none()
        if found is None:
            raise NotFound("Compliance control not found")
    if privacy_request_id is not None:
        found = session.execute(
            select(PrivacyRequest.id).where(
                PrivacyRequest.tenant_id == tenant_id,
                PrivacyRequest.id == privacy_request_id,
            )
        ).scalar_one_or_none()
        if found is None:
            raise NotFound("Privacy request not found")


def _safe_delete(ctx: PlatformContext, bucket: str, key: str, *, evidence_id: uuid.UUID) -> None:
    try:
        ctx.objects.delete(bucket, key)
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "evidence_storage_cleanup_failed bucket=%s evidence_id=%s error_type=%s",
            bucket,
            evidence_id,
            type(exc).__name__,
        )


def _evidence_view(row: EvidenceItem) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "control_id": str(row.control_id) if row.control_id else None,
        "privacy_request_id": str(row.privacy_request_id) if row.privacy_request_id else None,
        "title": row.title,
        "evidence_type": row.evidence_type,
        "file_name": row.file_name,
        "media_type": row.media_type,
        "byte_size": row.byte_size,
        "sha256": row.sha256,
        "scan_status": row.scan_status,
        "scan_detail": row.scan_detail,
        "external_ref": row.external_ref,
        "valid_until": row.valid_until.isoformat() if row.valid_until else None,
        "status": row.status,
        "collected_by": str(row.collected_by),
        "collected_at": row.collected_at.isoformat(),
        "verified_by": str(row.verified_by) if row.verified_by else None,
        "verified_at": row.verified_at.isoformat() if row.verified_at else None,
        "verification_notes": row.verification_notes,
        "created_at": row.created_at.isoformat(),
    }


def _upload_and_scan_file(
    ctx: PlatformContext,
    principal: Principal,
    *,
    evidence_id: uuid.UUID,
    file_name: str,
    data: bytes,
    scanner: Scanner | None = None,
) -> tuple[str, str, str, int, str, str, str | None]:
    media_type = validate_upload(data, ctx.settings.max_upload_bytes)
    clean_name = safe_filename(file_name)
    sha256 = hashlib.sha256(data).hexdigest()
    key = tenant_key(principal.tenant_id, f"privacy-evidence-{evidence_id}-{clean_name}")

    ctx.objects.put(ctx.objects.quarantine, key, data)
    active_scanner = scanner or scanner_for(ctx.settings)
    try:
        verdict = active_scanner.scan(data, media_type)
    except Exception:
        _safe_delete(ctx, ctx.objects.quarantine, key, evidence_id=evidence_id)
        raise

    if not isinstance(verdict, ScanVerdict) or not isinstance(verdict.clean, bool):
        return (
            key,
            clean_name,
            media_type,
            len(data),
            sha256,
            "quarantined",
            "scan_invalid_verdict",
        )
    if not verdict.clean:
        _safe_delete(ctx, ctx.objects.quarantine, key, evidence_id=evidence_id)
        _safe_delete(ctx, ctx.objects.released, key, evidence_id=evidence_id)
        return (
            key,
            clean_name,
            media_type,
            len(data),
            sha256,
            "rejected",
            verdict.detail[:500] if verdict.detail else "scan_rejected",
        )

    ctx.objects.put(ctx.objects.released, key, data)
    _safe_delete(ctx, ctx.objects.quarantine, key, evidence_id=evidence_id)
    return (
        key,
        clean_name,
        media_type,
        len(data),
        sha256,
        "clean",
        verdict.detail[:500] if verdict.detail else "clean",
    )


def register_evidence(
    ctx: PlatformContext,
    principal: Principal,
    *,
    title: str,
    evidence_type: str,
    control_id: uuid.UUID | None = None,
    privacy_request_id: uuid.UUID | None = None,
    file_name: str | None = None,
    data: bytes | None = None,
    external_ref: str | None = None,
    valid_until: date | None = None,
    scanner: Scanner | None = None,
) -> dict[str, Any]:
    if privacy_request_id is not None and control_id is None:
        _check_any_perm(ctx, principal, ("privacy.request.manage", "privacy.evidence.manage"))
    else:
        _check_any_perm(ctx, principal, ("privacy.evidence.manage",))

    clean_title = _require_non_empty(title, "title", max_len=200)
    if evidence_type not in VALID_EVIDENCE_TYPES:
        raise ValidationFailed(f"Unsupported evidence_type: {evidence_type}")
    if control_id is None and privacy_request_id is None:
        raise ValidationFailed(
            "Evidence must be associated with a control_id or privacy_request_id"
        )

    evidence_id = uuid.uuid4()
    now = _now_utc()

    storage_key: str | None = None
    clean_file_name: str | None = None
    media_type: str | None = None
    byte_size: int | None = None
    sha256: str | None = None
    scan_status: str = "not_applicable"
    scan_detail: str | None = None
    clean_ext_ref: str | None = None

    if evidence_type == "uploaded_file":
        if not file_name or data is None:
            raise ValidationFailed("uploaded_file evidence requires file_name and file bytes")
        if external_ref is not None:
            raise ValidationFailed("uploaded_file evidence cannot set external_ref")
    elif evidence_type == "external_reference":
        if external_ref is None:
            raise ValidationFailed("external_reference evidence requires external_ref")
        if data is not None or file_name is not None:
            raise ValidationFailed("external_reference evidence cannot include file upload fields")
        clean_ext_ref = validate_external_evidence_ref(external_ref, principal.tenant_id)
    else:
        if external_ref is not None or data is not None or file_name is not None:
            raise ValidationFailed(
                "system_attestation evidence cannot include file or external_ref fields"
            )

    # Verify tenant-scoped parent existence before any storage upload or scan.
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as pre_session:
        _verify_parents(
            pre_session,
            principal.tenant_id,
            control_id=control_id,
            privacy_request_id=privacy_request_id,
        )

    if evidence_type == "uploaded_file":
        assert file_name is not None and data is not None
        (
            storage_key,
            clean_file_name,
            media_type,
            byte_size,
            sha256,
            scan_status,
            scan_detail,
        ) = _upload_and_scan_file(
            ctx,
            principal,
            evidence_id=evidence_id,
            file_name=file_name,
            data=data,
            scanner=scanner,
        )
    elif clean_ext_ref is not None and clean_ext_ref.startswith("trust-object://"):
        obj_key = clean_ext_ref[len("trust-object://") :]
        try:
            ctx.objects.get(ctx.objects.released, obj_key)
        except Exception as exc:
            raise NotFound("Referenced released object not found") from exc

    try:
        with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
            _verify_parents(
                session,
                principal.tenant_id,
                control_id=control_id,
                privacy_request_id=privacy_request_id,
            )
            item = EvidenceItem(
                id=evidence_id,
                tenant_id=principal.tenant_id,
                control_id=control_id,
                privacy_request_id=privacy_request_id,
                title=clean_title,
                evidence_type=evidence_type,
                storage_key=storage_key,
                file_name=clean_file_name,
                media_type=media_type,
                byte_size=byte_size,
                sha256=sha256,
                scan_status=scan_status,
                scan_detail=scan_detail,
                external_ref=clean_ext_ref,
                valid_until=valid_until,
                status="collected",
                collected_by=principal.user_id,
                collected_at=now,
                created_at=now,
            )
            session.add(item)
            session.flush()

            emit_privacy_event(
                session,
                tenant_id=principal.tenant_id,
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="privacy.evidence.register",
                resource_kind="evidence_item",
                resource_id=item.id,
                correlation_id=principal.correlation_id,
                audit_metadata={
                    "status": item.status,
                    "evidence_type": item.evidence_type,
                    "scan_status": item.scan_status,
                },
            )
            return _evidence_view(item)
    except Exception:
        if storage_key is not None:
            _safe_delete(ctx, ctx.objects.quarantine, storage_key, evidence_id=evidence_id)
            _safe_delete(ctx, ctx.objects.released, storage_key, evidence_id=evidence_id)
        raise


def verify_evidence(
    ctx: PlatformContext,
    principal: Principal,
    *,
    evidence_id: uuid.UUID,
    verification_notes: str | None = None,
) -> dict[str, Any]:
    _check_any_perm(ctx, principal, ("privacy.evidence.manage",))
    if principal.kind != "human":
        raise Forbidden("Human principal required to verify evidence")

    clean_notes = (
        verification_notes.strip()
        if isinstance(verification_notes, str) and verification_notes.strip()
        else None
    )
    now = _now_utc()

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        item = session.execute(
            select(EvidenceItem)
            .where(
                EvidenceItem.tenant_id == principal.tenant_id,
                EvidenceItem.id == evidence_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if item is None:
            raise NotFound("Evidence item not found")

        if item.status not in ("draft", "collected"):
            raise Conflict(f"Cannot verify evidence item in status '{item.status}'")

        if item.evidence_type == "uploaded_file":
            if item.scan_status != "clean":
                raise Conflict(
                    f"Uploaded evidence cannot be verified when scan_status='{item.scan_status}'"
                )
            if item.storage_key is None:
                raise Conflict("Uploaded evidence is missing storage_key")
            try:
                released_bytes = ctx.objects.get(ctx.objects.released, item.storage_key)
            except Exception as exc:
                raise Conflict("Released evidence object is missing from storage") from exc
            if item.sha256 is None or hashlib.sha256(released_bytes).hexdigest() != item.sha256:
                raise Conflict("Released evidence object failed integrity verification")

        item.status = "verified"
        item.verified_by = principal.user_id
        item.verified_at = now
        item.verification_notes = clean_notes

        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.evidence.verify",
            resource_kind="evidence_item",
            resource_id=item.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "status": item.status,
                "evidence_type": item.evidence_type,
                "scan_status": item.scan_status,
            },
        )
        return _evidence_view(item)


def get_evidence(
    ctx: PlatformContext,
    principal: Principal,
    *,
    evidence_id: uuid.UUID,
) -> dict[str, Any]:
    _check_any_perm(ctx, principal, ("privacy.read",))
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        item = session.execute(
            select(EvidenceItem).where(
                EvidenceItem.tenant_id == principal.tenant_id,
                EvidenceItem.id == evidence_id,
            )
        ).scalar_one_or_none()
        if item is None:
            raise NotFound("Evidence item not found")
        return _evidence_view(item)


def list_evidence(
    ctx: PlatformContext,
    principal: Principal,
    *,
    control_id: uuid.UUID | None = None,
    privacy_request_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_any_perm(ctx, principal, ("privacy.read",))
    if limit < 1 or limit > MAX_PAGE_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
    if offset < 0:
        raise ValidationFailed("offset must be >= 0")
    if status is not None and status not in VALID_EVIDENCE_STATUSES:
        raise ValidationFailed(f"Unsupported evidence status filter: {status}")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        stmt = select(EvidenceItem).where(EvidenceItem.tenant_id == principal.tenant_id)
        if control_id is not None:
            stmt = stmt.where(EvidenceItem.control_id == control_id)
        if privacy_request_id is not None:
            stmt = stmt.where(EvidenceItem.privacy_request_id == privacy_request_id)
        if status is not None:
            stmt = stmt.where(EvidenceItem.status == status)
        rows = list(
            session.execute(
                stmt.order_by(EvidenceItem.collected_at.desc(), EvidenceItem.id.asc())
                .limit(limit)
                .offset(offset)
            ).scalars()
        )
        return [_evidence_view(row) for row in rows]
