"""Entity links (/api/v1/links)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal
from trust.platform.links import service

router = APIRouter(prefix="/api/v1/links", tags=["links"])


class LinkIn(BaseModel):
    from_type: str = Field(min_length=1, max_length=40)
    from_id: uuid.UUID
    to_type: str = Field(min_length=1, max_length=40)
    to_id: uuid.UUID
    relation: str = Field(min_length=1, max_length=30)
    note: str | None = Field(default=None, max_length=500)
    confidence: float | None = Field(default=None, ge=0, le=1)


@router.get("/types")
def link_types(p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return service.describe_types(p)


@router.get("")
def list_links(
    request: Request,
    entity_type: str = Query(min_length=1, max_length=40),
    entity_id: uuid.UUID = Query(),
    relation: str | None = Query(default=None, max_length=30),
    verified_only: bool = Query(default=False),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": service.list_links(
            get_ctx(request),
            p,
            entity_type=entity_type,
            entity_id=entity_id,
            relation=relation,
            verified_only=verified_only,
        )
    }


@router.post("", status_code=201)
def create_link(
    body: LinkIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return service.create_link(get_ctx(request), p, **body.model_dump())


@router.post("/{link_id}/verify")
def verify_link(
    link_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return service.verify_link(get_ctx(request), p, link_id)


@router.delete("/{link_id}")
def remove_link(
    link_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return service.remove_link(get_ctx(request), p, link_id)
