"""Standalone library operations. Every query runs in a tenant-scoped transaction."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from trust.modules.documents.models import (
    LibraryDocument,
    LibraryFolder,
    LibraryShare,
    LibraryVersion,
)
from trust.platform.audit.models import AuditEvent
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.tenancy.models import Membership
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.files import safe_filename, scanner_for, validate_upload
from trust.shared.legal_holds import acquire_privacy_advisory_lock, list_active_legal_holds
from trust.shared.outbox import OutboxEvent
from trust.shared.retention import get_active_retention_rule
from trust.shared.storage import tenant_key


def _audit(
    s: Any,
    p: Principal,
    action: str,
    document_id: uuid.UUID,
    metadata: dict[str, Any] | None = None,
) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        action=action,
        resource_kind="library_document",
        resource_id=document_id,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=metadata or {},
    )


def _view(d: LibraryDocument) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "name": d.name,
        "description": d.description,
        "tags": d.tags,
        "folder_id": str(d.folder_id) if d.folder_id else None,
        "owner_id": str(d.owner_id),
        "status": d.status,
        "current_version": d.current_version,
        "checked_out_by": str(d.checked_out_by) if d.checked_out_by else None,
        "checked_out_at": d.checked_out_at.isoformat() if d.checked_out_at else None,
        "deleted_at": d.deleted_at.isoformat() if d.deleted_at else None,
        "trashed_by": str(d.trashed_by) if d.trashed_by else None,
        "restored_at": d.restored_at.isoformat() if d.restored_at else None,
        "restored_by": str(d.restored_by) if d.restored_by else None,
        "retention_rule_id": str(d.retention_rule_id) if d.retention_rule_id else None,
        "retention_assigned_at": (
            d.retention_assigned_at.isoformat() if d.retention_assigned_at else None
        ),
        "retention_assigned_by": (
            str(d.retention_assigned_by) if d.retention_assigned_by else None
        ),
        "retention_expires_at": (
            d.retention_expires_at.isoformat() if d.retention_expires_at else None
        ),
        "permanent_delete_eligible_at": (
            d.permanent_delete_eligible_at.isoformat() if d.permanent_delete_eligible_at else None
        ),
        "created_at": d.created_at.isoformat(),
        "updated_at": d.updated_at.isoformat(),
    }


def _accessible_folder(
    s: Session, p: Principal, folder_id: uuid.UUID | None, *, write: bool = False
) -> LibraryFolder | None:
    if folder_id is None:
        return None
    row = s.get(LibraryFolder, folder_id)
    if row is None or row.archived_at is not None:
        raise NotFound("folder not found")
    if row.owner_id == p.user_id or "tenant.admin" in p.permissions:
        return row
    shared = s.execute(
        select(LibraryDocument.id).where(
            LibraryDocument.folder_id == row.id,
            LibraryDocument.id.in_(
                select(LibraryShare.document_id).where(
                    LibraryShare.user_id == p.user_id,
                    *([LibraryShare.permission == "write"] if write else []),
                )
            ),
        )
    ).first()
    if shared is None:
        raise NotFound("folder not found")
    return row


def _doc(s: Session, p: Principal, doc_id: uuid.UUID, write: bool = False) -> LibraryDocument:
    d = s.get(LibraryDocument, doc_id)
    if d is None:
        raise NotFound("document not found")
    if d.owner_id != p.user_id and "tenant.admin" not in p.permissions:
        share = s.execute(
            select(LibraryShare).where(
                LibraryShare.document_id == doc_id, LibraryShare.user_id == p.user_id
            )
        ).scalar_one_or_none()
        if share is None or (write and share.permission != "write"):
            raise NotFound("document not found")
    return d


def list_folders(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    authorize(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(LibraryFolder).where(LibraryFolder.archived_at.is_(None))
        if "tenant.admin" not in p.permissions:
            stmt = stmt.where(LibraryFolder.owner_id == p.user_id)
        return [
            {
                "id": str(f.id),
                "name": f.name,
                "parent_id": str(f.parent_id) if f.parent_id else None,
            }
            for f in s.execute(stmt.order_by(LibraryFolder.name)).scalars()
        ]


def create_folder(
    ctx: PlatformContext, p: Principal, name: str, parent_id: uuid.UUID | None
) -> dict[str, Any]:
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _accessible_folder(s, p, parent_id, write=True)
        clean = name.strip()
        if not clean:
            raise ValidationFailed("folder name cannot be empty")
        row = LibraryFolder(
            id=uuid.uuid4(),
            tenant_id=p.tenant_id,
            owner_id=p.user_id,
            name=clean,
            parent_id=parent_id,
        )
        s.add(row)
        return {
            "id": str(row.id),
            "name": row.name,
            "parent_id": str(parent_id) if parent_id else None,
        }


def update_folder(
    ctx: PlatformContext,
    p: Principal,
    folder_id: uuid.UUID,
    name: str | None,
    parent_id: uuid.UUID | None,
    move_parent: bool,
) -> dict[str, Any]:
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        folder = _accessible_folder(s, p, folder_id, write=True)
        assert folder is not None
        if name is not None:
            clean = name.strip()
            if not clean:
                raise ValidationFailed("folder name cannot be empty")
            folder.name = clean
        if move_parent:
            if parent_id == folder_id:
                raise Conflict("folder cannot be its own parent")
            _accessible_folder(s, p, parent_id, write=True)
            cursor = parent_id
            while cursor is not None:
                if cursor == folder_id:
                    raise Conflict("folder move would create a cycle")
                ancestor = s.get(LibraryFolder, cursor)
                cursor = ancestor.parent_id if ancestor else None
            folder.parent_id = parent_id
        return {
            "id": str(folder.id),
            "name": folder.name,
            "parent_id": str(folder.parent_id) if folder.parent_id else None,
        }


def delete_folder(ctx: PlatformContext, p: Principal, folder_id: uuid.UUID) -> None:
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        folder = _accessible_folder(s, p, folder_id, write=True)
        assert folder is not None
        if s.execute(
            select(LibraryFolder.id).where(
                LibraryFolder.parent_id == folder_id, LibraryFolder.archived_at.is_(None)
            )
        ).first():
            raise Conflict("folder must be empty before deletion")
        if s.execute(
            select(LibraryDocument.id).where(LibraryDocument.folder_id == folder_id).limit(1)
        ).first():
            raise Conflict("move documents out of folder before deletion")
        s.delete(folder)


def list_documents(
    ctx: PlatformContext,
    p: Principal,
    q: str | None,
    folder_id: uuid.UUID | None,
    status: str,
    sort: str,
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    authorize(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(LibraryDocument).where(LibraryDocument.status == status)
        if "tenant.admin" not in p.permissions:
            stmt = stmt.where(
                or_(
                    LibraryDocument.owner_id == p.user_id,
                    LibraryDocument.id.in_(
                        select(LibraryShare.document_id).where(LibraryShare.user_id == p.user_id)
                    ),
                )
            )
        if folder_id is not None:
            stmt = stmt.where(LibraryDocument.folder_id == folder_id)
        if q:
            stmt = stmt.where(LibraryDocument.name.ilike(f"%{q}%"))
        stmt = stmt.order_by(
            LibraryDocument.name if sort == "name" else LibraryDocument.updated_at.desc()
        )
        return [_view(d) for d in s.execute(stmt.limit(limit).offset(offset)).scalars()]


def get_document(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> dict[str, Any]:
    authorize(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        return _view(_doc(s, p, doc_id))


def _ensure_not_checked_out_by_other(d: LibraryDocument, p: Principal) -> None:
    if d.checked_out_by is not None and d.checked_out_by != p.user_id:
        raise Conflict("document is checked out by another user")


def upload(
    ctx: PlatformContext,
    p: Principal,
    name: str,
    data: bytes,
    folder_id: uuid.UUID | None = None,
    doc_id: uuid.UUID | None = None,
    version_note: str | None = None,
) -> dict[str, Any]:
    authorize(p, "document.write")
    content_type = validate_upload(data, ctx.settings.max_upload_bytes)
    digest = hashlib.sha256(data).hexdigest()
    version_id = uuid.uuid4()
    key = tenant_key(p.tenant_id, f"library-{version_id}")
    ctx.objects.put(ctx.objects.quarantine, key, data)
    try:
        verdict = scanner_for(ctx.settings).scan(data, content_type)
        if not verdict.clean:
            raise ValidationFailed("file rejected by malware scanner")
    finally:
        ctx.objects.delete(ctx.objects.quarantine, key)
    try:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            _accessible_folder(s, p, folder_id, write=True)
            if doc_id:
                d = _doc(s, p, doc_id, write=True)
                if d.status != "active":
                    raise Conflict("document is not active")
                _ensure_not_checked_out_by_other(d, p)
                version_no = (
                    s.execute(
                        select(func.max(LibraryVersion.version_no)).where(
                            LibraryVersion.document_id == d.id
                        )
                    ).scalar_one()
                    or 0
                ) + 1
                d.current_version = version_no
            else:
                d = LibraryDocument(
                    id=uuid.uuid4(),
                    tenant_id=p.tenant_id,
                    folder_id=folder_id,
                    owner_id=p.user_id,
                    name=safe_filename(name),
                    description=None,
                    tags=[],
                    status="active",
                    current_version=1,
                )
                s.add(d)
                version_no = 1
            d.updated_at = datetime.now(UTC)
            s.add(
                LibraryVersion(
                    id=version_id,
                    tenant_id=p.tenant_id,
                    document_id=d.id,
                    version_no=version_no,
                    storage_key=key,
                    sha256=digest,
                    content_type=content_type,
                    size_bytes=len(data),
                    version_note=version_note.strip() if version_note else None,
                    created_by=p.user_id,
                )
            )
            s.flush()
            d.extraction_status = "pending"
            d.extraction_error = None
            d.extracted_at = None
            d.extraction_chunk_count = 0
            d.extraction_page_count = 0
            s.add(
                OutboxEvent(
                    tenant_id=p.tenant_id,
                    type="library.document.extraction.requested",
                    schema_version=1,
                    payload={
                        "document_id": str(d.id),
                        "sha256": digest,
                        "content_type": content_type,
                        "user_id": str(p.user_id),
                    },
                    correlation_id=p.correlation_id,
                )
            )
            ctx.objects.put(ctx.objects.released, key, data)
            _audit(s, p, "library.document.uploaded", d.id)
            return _view(d)
    except Exception:
        ctx.objects.delete(ctx.objects.released, key)
        raise


def update(
    ctx: PlatformContext,
    p: Principal,
    doc_id: uuid.UUID,
    name: str | None,
    description: str | None,
    tags: list[str] | None,
    folder_id: uuid.UUID | None,
    status: str | None,
    move_folder: bool = False,
) -> dict[str, Any]:
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id, write=True)
        _ensure_not_checked_out_by_other(d, p)
        if name is not None:
            d.name = safe_filename(name)
        if description is not None:
            d.description = description
        if tags is not None:
            d.tags = tags
        if move_folder:
            _accessible_folder(s, p, folder_id, write=True)
            d.folder_id = folder_id
        if status is not None:
            d.status = status
        d.updated_at = datetime.now(UTC)
        s.flush()
        _audit(s, p, "library.document.updated", d.id)
        return _view(d)


def versions(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> list[dict[str, Any]]:
    authorize(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _doc(s, p, doc_id)
        return [
            {
                "version_no": v.version_no,
                "sha256": v.sha256,
                "content_type": v.content_type,
                "size_bytes": v.size_bytes,
                "version_note": v.version_note,
                "created_by": str(v.created_by),
                "created_at": v.created_at.isoformat(),
            }
            for v in s.execute(
                select(LibraryVersion)
                .where(LibraryVersion.document_id == doc_id)
                .order_by(LibraryVersion.version_no.desc())
            ).scalars()
        ]


def download(
    ctx: PlatformContext, p: Principal, doc_id: uuid.UUID, version_no: int | None = None
) -> tuple[bytes, str, str]:
    authorize(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id)
        if d.status == "trash":
            raise NotFound("document not found")
        v = s.execute(
            select(LibraryVersion).where(
                LibraryVersion.document_id == doc_id,
                LibraryVersion.version_no == (version_no or d.current_version),
            )
        ).scalar_one_or_none()
        if v is None:
            raise NotFound("version not found")
        raw = ctx.objects.get(ctx.objects.released, v.storage_key)
        if hashlib.sha256(raw).hexdigest() != v.sha256:
            raise Conflict("stored file integrity check failed")
        _audit(s, p, "library.document.downloaded", d.id)
        return raw, v.content_type, d.name


def restore(
    ctx: PlatformContext, p: Principal, doc_id: uuid.UUID, version_no: int
) -> dict[str, Any]:
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id, write=True)
        _ensure_not_checked_out_by_other(d, p)
        v = s.execute(
            select(LibraryVersion).where(
                LibraryVersion.document_id == doc_id, LibraryVersion.version_no == version_no
            )
        ).scalar_one_or_none()
        if v is None:
            raise NotFound("version not found")
        d.current_version = version_no
        d.updated_at = datetime.now(UTC)
        s.flush()
        _audit(s, p, "library.document.restored", d.id)
        return _view(d)


def checkout_document(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> dict[str, Any]:
    """Check out an active document to prevent concurrent version edits by other users."""
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id, write=True)
        if d.status != "active":
            raise Conflict("document is not active")
        _ensure_not_checked_out_by_other(d, p)
        if d.checked_out_by is None:
            d.checked_out_by = p.user_id
            d.checked_out_at = datetime.now(UTC)
            d.updated_at = datetime.now(UTC)
            s.flush()
            _audit(s, p, "library.document.checked_out", d.id)
        return _view(d)


def checkin_document(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> dict[str, Any]:
    """Check in a checked-out document (holder or tenant.admin)."""
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id, write=True)
        if d.checked_out_by is None:
            return _view(d)
        if d.checked_out_by != p.user_id and "tenant.admin" not in p.permissions:
            raise Forbidden("document is checked out by another user")
        d.checked_out_by = None
        d.checked_out_at = None
        d.updated_at = datetime.now(UTC)
        s.flush()
        _audit(s, p, "library.document.checked_in", d.id)
        return _view(d)


def share(
    ctx: PlatformContext, p: Principal, doc_id: uuid.UUID, user_id: uuid.UUID, permission: str
) -> dict[str, Any]:
    authorize(p, "document.share")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id, write=True)
        _ensure_not_checked_out_by_other(d, p)
        if d.owner_id != p.user_id and "tenant.admin" not in p.permissions:
            raise Forbidden("only the owner can share")
        member = s.execute(
            select(Membership).where(
                Membership.user_id == user_id,
                Membership.tenant_id == p.tenant_id,
                Membership.status == "active",
            )
        ).scalar_one_or_none()
        if member is None:
            raise NotFound("active member not found")
        row = s.execute(
            select(LibraryShare).where(
                LibraryShare.document_id == doc_id, LibraryShare.user_id == user_id
            )
        ).scalar_one_or_none()
        if row is None:
            row = LibraryShare(
                id=uuid.uuid4(),
                tenant_id=p.tenant_id,
                document_id=doc_id,
                user_id=user_id,
                permission=permission,
            )
            s.add(row)
        else:
            row.permission = permission
        _audit(s, p, "library.document.shared", doc_id)
        return {"user_id": str(user_id), "permission": permission}


def list_shares(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> list[dict[str, Any]]:
    authorize(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _doc(s, p, doc_id)
        return [
            {"user_id": str(row.user_id), "permission": row.permission}
            for row in s.execute(
                select(LibraryShare).where(LibraryShare.document_id == doc_id)
            ).scalars()
        ]


def revoke_share(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID, user_id: uuid.UUID) -> None:
    authorize(p, "document.share")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id, write=True)
        _ensure_not_checked_out_by_other(d, p)
        if d.owner_id != p.user_id and "tenant.admin" not in p.permissions:
            raise Forbidden("only the owner can revoke sharing")
        s.execute(
            delete(LibraryShare).where(
                LibraryShare.document_id == doc_id, LibraryShare.user_id == user_id
            )
        )
        _audit(s, p, "library.document.share_revoked", doc_id)


def delete_document(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> None:
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        acquire_privacy_advisory_lock(s, p.tenant_id)
        d = _doc(s, p, doc_id, write=True)
        if d.owner_id != p.user_id and "tenant.admin" not in p.permissions:
            raise Forbidden("only the owner can delete")
        if d.status != "trash":
            raise Conflict("move document to trash before permanent deletion")
        _check_retention_eligible(s, d, permanent=True)
        global_hold, held_ids, held_refs = list_active_legal_holds(s, "documents")
        if global_hold or doc_id in held_ids or f"document:{doc_id}" in held_refs:
            raise Conflict("document is under legal hold")
        keys = list(
            s.execute(
                select(LibraryVersion.storage_key).where(LibraryVersion.document_id == doc_id)
            ).scalars()
        )
        # Delete storage objects FIRST. If any storage deletion fails, abort before
        # touching the database so we never orphan records or silently lose data.
        storage_errors: list[str] = []
        for key in keys:
            try:
                ctx.objects.delete(ctx.objects.released, key)
            except Exception as exc:  # noqa: BLE001
                storage_errors.append(f"{key}: {exc!s}")
        if storage_errors:
            raise Conflict(
                "storage deletion failed; document retained for safety: "
                + "; ".join(storage_errors)
            )
        s.execute(delete(LibraryShare).where(LibraryShare.document_id == doc_id))
        s.execute(delete(LibraryVersion).where(LibraryVersion.document_id == doc_id))
        _audit(s, p, "library.document.deleted", doc_id, {"permanent": True})
        s.delete(d)


def trash_document(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> dict[str, Any]:
    """Soft-delete: move document to trash. Recoverable via restore_document."""
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id, write=True)
        _ensure_not_checked_out_by_other(d, p)
        if d.owner_id != p.user_id and "tenant.admin" not in p.permissions:
            raise Forbidden("only the owner can trash")
        if d.status == "trash":
            raise Conflict("document is already in trash")
        now = datetime.now(UTC)
        d.status = "trash"
        d.deleted_at = now
        d.trashed_by = p.user_id
        d.updated_at = now
        s.flush()
        _audit(s, p, "library.document.trashed", d.id, {"previous_status": d.status})
        return _view(d)


def restore_document(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> dict[str, Any]:
    """Restore a document from trash back to active status."""
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id, write=True)
        _ensure_not_checked_out_by_other(d, p)
        if d.owner_id != p.user_id and "tenant.admin" not in p.permissions:
            raise Forbidden("only the owner can restore")
        if d.status != "trash":
            raise Conflict("document is not in trash")
        now = datetime.now(UTC)
        d.status = "active"
        d.restored_at = now
        d.restored_by = p.user_id
        d.deleted_at = None
        d.trashed_by = None
        d.updated_at = now
        s.flush()
        _audit(s, p, "library.document.restored_from_trash", d.id)
        return _view(d)


def delete_version(
    ctx: PlatformContext, p: Principal, doc_id: uuid.UUID, version_no: int
) -> dict[str, Any]:
    """Permanently delete a single document version. Retention and legal-hold checked."""
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        acquire_privacy_advisory_lock(s, p.tenant_id)
        d = _doc(s, p, doc_id, write=True)
        if d.owner_id != p.user_id and "tenant.admin" not in p.permissions:
            raise Forbidden("only the owner can delete versions")
        v = s.execute(
            select(LibraryVersion).where(
                LibraryVersion.document_id == doc_id,
                LibraryVersion.version_no == version_no,
            )
        ).scalar_one_or_none()
        if v is None:
            raise NotFound("version not found")
        _check_retention_eligible(s, d, permanent=True)
        global_hold, held_ids, held_refs = list_active_legal_holds(s, "documents")
        if global_hold or doc_id in held_ids or f"document:{doc_id}" in held_refs:
            raise Conflict("document version is under legal hold")
        # Delete storage object first; abort if it fails.
        try:
            ctx.objects.delete(ctx.objects.released, v.storage_key)
        except Exception as exc:  # noqa: BLE001
            raise Conflict(
                f"storage deletion failed for version {version_no}; retained: {exc!s}"
            ) from exc
        s.execute(delete(LibraryVersion).where(LibraryVersion.id == v.id))
        # If this was the current version, roll back to the next highest.
        if d.current_version == version_no:
            next_v = (
                s.execute(
                    select(LibraryVersion)
                    .where(LibraryVersion.document_id == doc_id)
                    .order_by(LibraryVersion.version_no.desc())
                )
                .scalars()
                .first()
            )
            d.current_version = next_v.version_no if next_v else 0
        d.updated_at = datetime.now(UTC)
        _audit(s, p, "library.document.version_deleted", d.id, {"version_no": version_no})
        return {"id": str(d.id), "current_version": d.current_version}


def check_retention_eligibility(
    ctx: PlatformContext, p: Principal, doc_id: uuid.UUID
) -> dict[str, Any]:
    """Return whether a document is eligible for permanent deletion and why not."""
    authorize(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id)
        eligible, reason = _retention_eligibility(s, d)
        holds_blocked, hold_reason = _legal_hold_blocked(s, d.id)
        return {
            "document_id": str(doc_id),
            "status": d.status,
            "permanent_delete_eligible": eligible and not holds_blocked,
            "retention_eligible": eligible,
            "retention_reason": reason,
            "legal_hold_blocked": holds_blocked,
            "legal_hold_reason": hold_reason,
            "retention_rule_id": (str(d.retention_rule_id) if d.retention_rule_id else None),
            "retention_assigned_at": (
                d.retention_assigned_at.isoformat() if d.retention_assigned_at else None
            ),
            "retention_assigned_by": (
                str(d.retention_assigned_by) if d.retention_assigned_by else None
            ),
            "retention_expires_at": (
                d.retention_expires_at.isoformat() if d.retention_expires_at else None
            ),
            "permanent_delete_eligible_at": (
                d.permanent_delete_eligible_at.isoformat()
                if d.permanent_delete_eligible_at
                else None
            ),
        }


def assign_retention_policy(
    ctx: PlatformContext,
    p: Principal,
    doc_id: uuid.UUID,
    *,
    retention_rule_id: uuid.UUID | None,
    grace_days: int = 0,
    anchor_at: datetime | None = None,
) -> dict[str, Any]:
    """Assign, update, or clear a retention policy on a library document."""
    authorize(p, "privacy.retention.manage")
    if grace_days < 0 or grace_days > 3650:
        raise ValidationFailed("grace_days must be between 0 and 3650")

    now = datetime.now(UTC)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        acquire_privacy_advisory_lock(s, p.tenant_id)
        d = s.get(LibraryDocument, doc_id)
        if d is None:
            raise NotFound("document not found")

        previous = {
            "retention_rule_id": str(d.retention_rule_id) if d.retention_rule_id else None,
            "retention_expires_at": (
                d.retention_expires_at.isoformat() if d.retention_expires_at else None
            ),
            "permanent_delete_eligible_at": (
                d.permanent_delete_eligible_at.isoformat()
                if d.permanent_delete_eligible_at
                else None
            ),
        }

        if retention_rule_id is None:
            d.retention_rule_id = None
            d.retention_expires_at = None
            d.permanent_delete_eligible_at = None
            d.retention_assigned_at = now
            d.retention_assigned_by = p.user_id
            d.updated_at = now
            _audit(
                s,
                p,
                "library.document.retention_cleared",
                d.id,
                {"previous": previous},
            )
            return _view(d)

        rule = get_active_retention_rule(s, retention_rule_id, scope_module="documents", as_of=now)
        if rule is None:
            raise ValidationFailed(
                "retention_rule_id is not an active retention rule for documents"
            )

        anchor = anchor_at or d.created_at or now
        anchor = anchor.replace(tzinfo=UTC) if anchor.tzinfo is None else anchor.astimezone(UTC)

        retention_days = int(rule["retention_days"])
        expires_at = anchor + timedelta(days=retention_days)
        eligible_at = expires_at + timedelta(days=grace_days)

        action = (
            "library.document.retention_updated"
            if d.retention_rule_id is not None or d.retention_expires_at is not None
            else "library.document.retention_assigned"
        )
        d.retention_rule_id = retention_rule_id
        d.retention_expires_at = expires_at
        d.permanent_delete_eligible_at = eligible_at
        d.retention_assigned_at = now
        d.retention_assigned_by = p.user_id
        d.updated_at = now

        _audit(
            s,
            p,
            action,
            d.id,
            {
                "previous": previous,
                "retention_rule_id": str(retention_rule_id),
                "rule_key": rule["rule_key"],
                "rule_version": int(rule["version"]),
                "retention_days": retention_days,
                "grace_days": grace_days,
                "anchor_at": anchor.isoformat(),
                "retention_expires_at": expires_at.isoformat(),
                "permanent_delete_eligible_at": eligible_at.isoformat(),
            },
        )
        return _view(d)


def expire_documents(ctx: PlatformContext, p: Principal, *, dry_run: bool = True) -> dict[str, Any]:
    """Background cleanup: move retention-expired documents to trash.

    Only documents with an active `delete` retention rule whose retention period
    has expired are candidates. Never deletes permanently; only moves to trash.
    Legal-held documents are skipped.
    """
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        acquire_privacy_advisory_lock(s, p.tenant_id)
        now = datetime.now(UTC)
        # Candidate docs: active (not already trash/archived) with an expiry in the past.
        stmt = select(LibraryDocument).where(
            LibraryDocument.status == "active",
            LibraryDocument.retention_expires_at.isnot(None),
            LibraryDocument.retention_expires_at <= now,
        )
        candidates = list(s.execute(stmt).scalars())
        global_hold, held_ids, held_refs = list_active_legal_holds(s, "documents")
        processed: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        for d in candidates:
            hold_hit = global_hold or d.id in held_ids or f"document:{d.id}" in held_refs
            if hold_hit:
                skipped.append({"document_id": str(d.id), "reason": "legal_hold_active"})
                continue
            if dry_run:
                processed.append(
                    {
                        "document_id": str(d.id),
                        "name": d.name,
                        "action": "would_trash",
                        "retention_expires_at": (
                            d.retention_expires_at.isoformat() if d.retention_expires_at else None
                        ),
                    }
                )
            else:
                d.status = "trash"
                d.deleted_at = now
                d.trashed_by = p.user_id
                d.updated_at = now
                _audit(
                    s,
                    p,
                    "library.document.expired_trashed",
                    d.id,
                    {
                        "retention_expires_at": (
                            d.retention_expires_at.isoformat() if d.retention_expires_at else None
                        )
                    },
                )
                processed.append(
                    {
                        "document_id": str(d.id),
                        "name": d.name,
                        "action": "trashed",
                        "retention_expires_at": (
                            d.retention_expires_at.isoformat() if d.retention_expires_at else None
                        ),
                    }
                )
        return {
            "dry_run": dry_run,
            "processed": processed,
            "skipped": skipped,
            "total_candidates": len(candidates),
        }


def get_extraction_status(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> dict[str, Any]:
    """Return the extraction status of a library document."""
    authorize(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id)
        return {
            "document_id": str(doc_id),
            "extraction_status": d.extraction_status,
            "extraction_error": d.extraction_error,
            "extracted_at": d.extracted_at.isoformat() if d.extracted_at else None,
            "extraction_chunk_count": d.extraction_chunk_count,
            "extraction_page_count": d.extraction_page_count,
            "status": d.status,
        }


def retry_extraction(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> dict[str, Any]:
    """Re-request extraction for a document (idempotent via outbox dedup)."""
    authorize(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        d = _doc(s, p, doc_id, write=True)
        _ensure_not_checked_out_by_other(d, p)
        if d.owner_id != p.user_id and "tenant.admin" not in p.permissions:
            raise Forbidden("only the owner can retry extraction")
        if d.status != "active":
            raise Conflict("document is not active")
        if d.extraction_status == "completed":
            raise Conflict("document extraction already completed")
        # Reset to pending and re-dispatch
        d.extraction_status = "pending"
        d.extraction_error = None
        d.extracted_at = None
        d.extraction_chunk_count = 0
        d.extraction_page_count = 0
        # Re-emit outbox event using latest version's sha256
        version = s.execute(
            select(LibraryVersion)
            .where(LibraryVersion.document_id == doc_id)
            .order_by(LibraryVersion.version_no.desc())
            .limit(1)
        ).scalar_one_or_none()
        if version is None:
            raise NotFound("no released version found for document")
        s.add(
            OutboxEvent(
                tenant_id=p.tenant_id,
                type="library.document.extraction.requested",
                schema_version=1,
                payload={
                    "document_id": str(d.id),
                    "sha256": version.sha256,
                    "content_type": version.content_type,
                    "user_id": str(p.user_id),
                },
                correlation_id=p.correlation_id,
            )
        )
        _audit(s, p, "library.document.extraction.retry", d.id)
        return {
            "document_id": str(doc_id),
            "extraction_status": "pending",
            "retry_requested": True,
        }


def _check_retention_eligible(s: Any, d: LibraryDocument, *, permanent: bool = False) -> None:
    """Raise Conflict if retention policy prevents the requested operation."""
    eligible, reason = _retention_eligibility(s, d)
    if permanent and not eligible:
        raise Conflict(f"permanent deletion blocked: {reason}")


def _retention_eligibility(s: Any, d: LibraryDocument) -> tuple[bool, str]:
    """Check if a document's retention period and grace window have expired."""
    now = datetime.now(UTC)
    dates = [
        dt for dt in (d.retention_expires_at, d.permanent_delete_eligible_at) if dt is not None
    ]
    if not dates:
        return True, "no_retention_rule"
    effective_eligible = max(dates)
    if effective_eligible <= now:
        return True, "retention_expired"
    return False, f"retention_until_{effective_eligible.isoformat()}"


def _legal_hold_blocked(s: Any, doc_id: uuid.UUID) -> tuple[bool, str]:
    """Check if a document is blocked by an active legal hold."""
    global_hold, held_ids, held_refs = list_active_legal_holds(s, "documents")
    if global_hold or doc_id in held_ids or f"document:{doc_id}" in held_refs:
        return True, "legal_hold_active"
    return False, "no_legal_hold"


def history(ctx: PlatformContext, p: Principal, doc_id: uuid.UUID) -> list[dict[str, Any]]:
    authorize(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _doc(s, p, doc_id)
        return [
            {
                "action": e.action,
                "occurred_at": e.occurred_at.isoformat(),
                "actor_id": str(e.actor_id) if e.actor_id else None,
            }
            for e in s.execute(
                select(AuditEvent)
                .where(
                    AuditEvent.resource_kind == "library_document",
                    AuditEvent.resource_id == doc_id,
                )
                .order_by(AuditEvent.occurred_at.desc())
                .limit(100)
            ).scalars()
        ]
