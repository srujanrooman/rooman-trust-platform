"""Workflow HTTP API (/api/v1/workflows*)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from trust.modules.workflow import service
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal

router = APIRouter(prefix="/api/v1", tags=["workflow"])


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
) -> dict[str, Any]:
    return {"items": service.list_workflows(get_ctx(request), p)}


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
    return service.create_task(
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
    return service.complete_task(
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
