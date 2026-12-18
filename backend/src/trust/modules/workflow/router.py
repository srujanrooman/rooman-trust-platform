"""Workflow HTTP API (/api/v1/workflow/tasks* and /api/v1/workflows*)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.modules.workflow import service
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal

router = APIRouter(prefix="/api/v1", tags=["workflow"])


# ------------------------------------------------------------------ Standalone task endpoints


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


@router.post("/workflow/tasks", status_code=201)
def create_standalone_task(
    body: TaskCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.create_task(
        get_ctx(request),
        p,
        title=body.title,
        description=body.description,
        assignee_id=body.assignee_id,
        due_at=body.due_at,
    )
    return TaskOut(**result)


@router.get("/workflow/tasks")
def list_standalone_tasks(
    request: Request,
    p: Principal = Depends(get_principal),
    status: str | None = Query(default=None, pattern="^(pending|in_progress|completed|rejected)$"),
    assignee_id: uuid.UUID | None = Query(default=None),
    include_overdue: bool = Query(default=False),
    limit: int = Query(default=service.DEFAULT_PAGE_SIZE, ge=1, le=service.MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """Paged task list: ``{items, total, limit, offset}``."""
    page = service.list_tasks(
        get_ctx(request),
        p,
        status=status,
        assignee_id=assignee_id,
        include_overdue=include_overdue,
        limit=limit,
        offset=offset,
    )
    return {**page, "items": [TaskOut(**i) for i in page["items"]]}


@router.get("/workflow/tasks/overdue")
def list_overdue_tasks(
    request: Request,
    p: Principal = Depends(get_principal),
    limit: int = Query(default=service.DEFAULT_PAGE_SIZE, ge=1, le=service.MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    page = service.get_overdue_tasks(get_ctx(request), p, limit=limit, offset=offset)
    return {**page, "items": [TaskOut(**i) for i in page["items"]]}


@router.get("/workflow/tasks/{task_id}")
def get_standalone_task(
    task_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.get_task(get_ctx(request), p, task_id)
    return TaskOut(**result)


@router.patch("/workflow/tasks/{task_id}/assign")
def assign_standalone_task(
    task_id: uuid.UUID,
    body: TaskAssignIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.assign_task(get_ctx(request), p, task_id, assignee_id=body.assignee_id)
    return TaskOut(**result)


@router.post("/workflow/tasks/{task_id}/complete")
def complete_standalone_task(
    task_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.complete_task(get_ctx(request), p, task_id)
    return TaskOut(**result)


@router.post("/workflow/tasks/{task_id}/reject")
def reject_standalone_task(
    task_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> TaskOut:
    result = service.reject_task(get_ctx(request), p, task_id)
    return TaskOut(**result)


# ------------------------------------------------------------------ State-machine workflow endpoints


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    contract_id: uuid.UUID | None = Field(default=None, alias="contractId")
    form_id: uuid.UUID | None = Field(default=None, alias="formId")

    model_config = {"populate_by_name": True}


class TaskCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    required_for_state: str | None = Field(default=None, max_length=50)
    assignee_id: uuid.UUID | None = None


class TransitionTrigger(BaseModel):
    target_state: str = Field(min_length=1, max_length=50)
    task_ids: list[uuid.UUID] | None = Field(default=None)


@router.post("/workflows", status_code=201)
def create_workflow(
    body: WorkflowCreate,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.create_workflow(
        get_ctx(request),
        p,
        name=body.name,
        description=body.description,
        contract_id=body.contract_id,
        form_id=body.form_id,
    )


@router.get("/workflows")
def list_workflows(
    request: Request,
    p: Principal = Depends(get_principal),
    limit: int = Query(default=service.DEFAULT_PAGE_SIZE, ge=1, le=service.MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return service.list_workflows(get_ctx(request), p, limit=limit, offset=offset)


@router.get("/workflows/{workflow_id}")
def get_workflow(
    workflow_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.get_workflow(get_ctx(request), p, workflow_id)


@router.post("/workflows/{workflow_id}/tasks", status_code=201)
def create_task(
    workflow_id: uuid.UUID,
    body: TaskCreate,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.create_workflow_task(
        get_ctx(request),
        p,
        workflow_id=workflow_id,
        name=body.name,
        description=body.description,
        required_for_state=body.required_for_state,
        assignee_id=body.assignee_id,
    )


@router.post("/workflows/{workflow_id}/tasks/{task_id}/complete")
def complete_task(
    workflow_id: uuid.UUID,
    task_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.complete_workflow_task(
        get_ctx(request),
        p,
        workflow_id=workflow_id,
        task_id=task_id,
    )


@router.post("/workflows/{workflow_id}/transitions")
def trigger_transition(
    workflow_id: uuid.UUID,
    body: TransitionTrigger,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.trigger_transition(
        get_ctx(request),
        p,
        workflow_id=workflow_id,
        target_state=body.target_state,
        task_ids=body.task_ids,
    )
