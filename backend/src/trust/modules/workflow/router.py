"""Workflow task HTTP API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.modules.workflow import service
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.auth import get_ctx, get_principal

router = APIRouter(prefix="/api/v1/workflow", tags=["workflow"])


def _ctx(request: Request) -> PlatformContext:
    return get_ctx(request)


class TaskCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(None, max_length=5000)
    assignee_id: uuid.UUID | None = None
    due_at: datetime | None = None


class TaskAssignIn(BaseModel):
    assignee_id: uuid.UUID | None = None


class TaskOut(BaseModel):
    id: str
    tenant_id: str
    title: str
    description: str | None
    status: str
    assignee_id: str | None
    assigner_id: str | None
    due_at: str | None
    completed_at: str | None
    completed_by: str | None
    created_by: str
    created_at: str
    updated_at: str
    is_overdue: bool


@router.post("/tasks", status_code=201)
def create_workflow_task(
    body: TaskCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.create_task(
        _ctx(request),
        p,
        title=body.title,
        description=body.description,
        assignee_id=body.assignee_id,
        due_at=body.due_at,
    )
    return TaskOut(**result)


@router.get("/tasks")
def list_workflow_tasks(
    request: Request,
    p: Principal = Depends(get_principal),
    status: str | None = Query(default=None, pattern="^(pending|in_progress|completed|rejected)$"),
    assignee_id: uuid.UUID | None = Query(default=None),
    include_overdue: bool = Query(default=False),
) -> dict[str, Any]:
    items = service.list_tasks(
        _ctx(request),
        p,
        status=status,
        assignee_id=assignee_id,
        include_overdue=include_overdue,
    )
    return {"items": [TaskOut(**i) for i in items]}


@router.get("/tasks/{task_id:uuid}")
def get_workflow_task(
    task_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.get_task(_ctx(request), p, task_id)
    return TaskOut(**result)


@router.patch("/tasks/{task_id}/assign")
def assign_workflow_task(
    task_id: uuid.UUID,
    body: TaskAssignIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.assign_task(_ctx(request), p, task_id, assignee_id=body.assignee_id)
    return TaskOut(**result)


@router.post("/tasks/{task_id}/complete")
def complete_workflow_task(
    task_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.complete_task(_ctx(request), p, task_id)
    return TaskOut(**result)


@router.post("/tasks/{task_id}/reject")
def reject_workflow_task(
    task_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.reject_task(_ctx(request), p, task_id)
    return TaskOut(**result)


@router.get("/tasks/overdue")
def list_overdue_tasks(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    items = service.get_overdue_tasks(_ctx(request), p)
    return {"items": [TaskOut(**i) for i in items]}
