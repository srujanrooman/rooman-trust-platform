"""Standalone document library HTTP API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from trust.modules.documents import library
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
UPLOAD_FILE = File(...)
FOLDER_FORM = Form(None)
VERSION_NOTE_FORM = Form(None)


class FolderIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    parent_id: uuid.UUID | None = None


class FolderUpdateIn(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    parent_id: uuid.UUID | None = None


class UpdateIn(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=1000)
    tags: list[str] | None = Field(None, max_length=30)
    folder_id: uuid.UUID | None = None
    status: str | None = Field(None, pattern="^(active|archived|trash)$")


class ShareIn(BaseModel):
    user_id: uuid.UUID
    permission: str = Field(pattern="^(read|write)$")


class RetentionAssignIn(BaseModel):
    retention_rule_id: uuid.UUID | None = None
    grace_days: int = Field(default=0, ge=0, le=3650)
    anchor_at: datetime | None = None


@router.get("/folders")
def folders(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return {"items": library.list_folders(get_ctx(request), p)}


@router.post("/folders", status_code=201)
def create_folder(
    body: FolderIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.create_folder(get_ctx(request), p, body.name, body.parent_id)


@router.patch("/folders/{folder_id}")
def update_folder(
    folder_id: uuid.UUID,
    body: FolderUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return library.update_folder(
        get_ctx(request),
        p,
        folder_id,
        body.name,
        body.parent_id,
        "parent_id" in body.model_fields_set,
    )


@router.delete("/folders/{folder_id}", status_code=204)
def delete_folder(
    folder_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> None:
    library.delete_folder(get_ctx(request), p, folder_id)


@router.get("")
def list_documents(
    request: Request,
    q: str | None = Query(None, max_length=200),
    folder_id: uuid.UUID | None = None,
    status: str = Query("active", pattern="^(active|archived|trash)$"),
    sort: str = Query("recent", pattern="^(recent|name)$"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": library.list_documents(
            get_ctx(request), p, q, folder_id, status, sort, limit, offset
        )
    }


@router.post("", status_code=201)
async def upload(
    request: Request,
    file: UploadFile = UPLOAD_FILE,
    folder_id: uuid.UUID | None = FOLDER_FORM,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    data = await file.read(get_ctx(request).settings.max_upload_bytes + 1)
    return library.upload(get_ctx(request), p, file.filename or "document", data, folder_id)


@router.get("/{doc_id}")
def detail(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.get_document(get_ctx(request), p, doc_id)


@router.patch("/{doc_id}")
def update(
    doc_id: uuid.UUID, body: UpdateIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.update(
        get_ctx(request),
        p,
        doc_id,
        body.name,
        body.description,
        body.tags,
        body.folder_id,
        body.status,
        "folder_id" in body.model_fields_set,
    )


@router.post("/{doc_id}/versions", status_code=201)
async def upload_version(
    doc_id: uuid.UUID,
    request: Request,
    file: UploadFile = UPLOAD_FILE,
    version_note: str | None = VERSION_NOTE_FORM,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    data = await file.read(get_ctx(request).settings.max_upload_bytes + 1)
    return library.upload(
        get_ctx(request),
        p,
        file.filename or "document",
        data,
        doc_id=doc_id,
        version_note=version_note,
    )


@router.get("/{doc_id}/versions")
def versions(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": library.versions(get_ctx(request), p, doc_id)}


@router.post("/{doc_id}/versions/{version_no}/restore")
def restore(
    doc_id: uuid.UUID, version_no: int, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.restore(get_ctx(request), p, doc_id, version_no)


@router.post("/{doc_id}/checkout")
def checkout(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.checkout_document(get_ctx(request), p, doc_id)


@router.post("/{doc_id}/checkin")
def checkin(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.checkin_document(get_ctx(request), p, doc_id)


@router.get("/{doc_id}/download")
def download(
    doc_id: uuid.UUID,
    request: Request,
    version_no: int | None = None,
    p: Principal = Depends(get_principal),
) -> Response:
    raw, ctype, name = library.download(get_ctx(request), p, doc_id, version_no)
    return Response(
        raw,
        media_type=ctype,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{doc_id}/preview")
def preview(doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)) -> Response:
    raw, ctype, _ = library.download(get_ctx(request), p, doc_id)
    return Response(
        raw,
        media_type=ctype,
        headers={
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )


@router.post("/{doc_id}/shares")
def share(
    doc_id: uuid.UUID, body: ShareIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.share(get_ctx(request), p, doc_id, body.user_id, body.permission)


@router.get("/{doc_id}/shares")
def shares(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": library.list_shares(get_ctx(request), p, doc_id)}


@router.delete("/{doc_id}/shares/{user_id}", status_code=204)
def revoke_share(
    doc_id: uuid.UUID, user_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> None:
    library.revoke_share(get_ctx(request), p, doc_id, user_id)


@router.patch("/{doc_id}/trash")
def trash_document(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.trash_document(get_ctx(request), p, doc_id)


@router.patch("/{doc_id}/restore")
def restore_document(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.restore_document(get_ctx(request), p, doc_id)


@router.get("/{doc_id}/retention-check")
def check_retention_eligibility(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.check_retention_eligibility(get_ctx(request), p, doc_id)


@router.put("/{doc_id}/retention")
def assign_retention_policy(
    doc_id: uuid.UUID,
    body: RetentionAssignIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return library.assign_retention_policy(
        get_ctx(request),
        p,
        doc_id,
        retention_rule_id=body.retention_rule_id,
        grace_days=body.grace_days,
        anchor_at=body.anchor_at,
    )


@router.get("/{doc_id}/extraction")
def extraction_status(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.get_extraction_status(get_ctx(request), p, doc_id)


@router.post("/{doc_id}/extraction/retry")
def retry_extraction(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return library.retry_extraction(get_ctx(request), p, doc_id)


@router.delete("/{doc_id}/versions/{version_no}", status_code=200)
def delete_version(
    doc_id: uuid.UUID,
    version_no: int,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return library.delete_version(get_ctx(request), p, doc_id, version_no)


@router.post("/expire")
def expire_documents(
    request: Request,
    dry_run: bool = Query(True),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return library.expire_documents(get_ctx(request), p, dry_run=dry_run)


@router.delete("/{doc_id}", status_code=204)
def delete_document(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> None:
    library.delete_document(get_ctx(request), p, doc_id)


@router.get("/{doc_id}/history")
def history(
    doc_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": library.history(get_ctx(request), p, doc_id)}
