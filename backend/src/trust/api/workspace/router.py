"""Workspace dashboard and global search HTTP router."""

from __future__ import annotations

import uuid
from typing import Any, cast

from fastapi import APIRouter, Depends, Query, Request

from trust.api.workspace import service
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.auth import get_principal

router = APIRouter(prefix="/api/v1/workspace", tags=["workspace"])


def get_ctx(request: Request) -> PlatformContext:
    return cast(PlatformContext, request.app.state.ctx)


@router.get("/dashboard")
def workspace_dashboard(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.get_workspace_dashboard(get_ctx(request), p)


@router.get("/search")
def workspace_search(
    request: Request,
    q: str = Query(min_length=2, max_length=120),
    category: str = Query(default="all", max_length=32),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    folder_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, pattern="^(active|archived|trash|all)$"),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.search_workspace(
        get_ctx(request),
        p,
        query=q,
        category=category,
        limit=limit,
        offset=offset,
        folder_id=folder_id,
        status=status,
    )
