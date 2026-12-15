"""Workflow business logic with tenant RLS, authorization, and audit logging."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from trust.modules.workflow.models import (
    DEFAULT_TRANSITIONS,
    TransitionError,
    Workflow,
    WorkflowError,
    WorkflowNotFoundError,
    WorkflowPermissionError,
    WorkflowTask,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session


def _ensure_internal(p: Principal) -> None:
    if p.user_kind == "external":
        raise WorkflowPermissionError("external users cannot manage internal workflows")


def _task_dict(t: WorkflowTask) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "workflow_id": str(t.workflow_id),
        "name": t.name,
        "description": t.description,
        "required_for_state": t.required_for_state,
        "assignee_id": str(t.assignee_id) if t.assignee_id else None,
        "status": t.status,
        "completed_at": t.completed_at.isoformat() if t.completed_at else None,
        "completed_by": str(t.completed_by) if t.completed_by else None,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def _workflow_dict(w: Workflow, tasks: list[WorkflowTask] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(w.id),
        "name": w.name,
        "description": w.description,
        "state": w.current_state,
        "contract_id": str(w.contract_id) if w.contract_id else None,
        "form_id": str(w.form_id) if w.form_id else None,
        "created_at": w.created_at.isoformat() if w.created_at else None,
        "updated_at": w.updated_at.isoformat() if w.updated_at else None,
    }
    if tasks is not None:
        data["tasks"] = [_task_dict(t) for t in tasks]
    return data


def list_workflows(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    """List workflows belonging to the caller's tenant."""
    authorize(p, "workflow.task.complete")
    _ensure_internal(p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.execute(select(Workflow).order_by(Workflow.created_at.desc())).scalars().all()
        return [_workflow_dict(w) for w in rows]


def get_workflow(ctx: PlatformContext, p: Principal, workflow_id: uuid.UUID) -> dict[str, Any]:
    """Get a single workflow and its tasks."""
    authorize(p, "workflow.task.complete")
    _ensure_internal(p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        w = s.get(Workflow, workflow_id)
        if w is None:
            raise WorkflowNotFoundError("workflow not found")
        tasks = (
            s.execute(
                select(WorkflowTask)
                .where(WorkflowTask.workflow_id == w.id)
                .order_by(WorkflowTask.created_at.asc())
            )
            .scalars()
            .all()
        )
        return _workflow_dict(w, list(tasks))


def create_workflow(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    description: str | None = None,
    contract_id: uuid.UUID | None = None,
    form_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Create a new workflow instance."""
    authorize(p, "workflow.task.complete")
    _ensure_internal(p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        w = Workflow(
            tenant_id=p.tenant_id,
            contract_id=contract_id,
            form_id=form_id,
            name=name,
            description=description,
        )
        s.add(w)
        try:
            s.flush()
        except IntegrityError as exc:
            raise WorkflowError("workflow already exists for this contract or form") from exc
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            action="workflow.created",
            resource_kind="workflow",
            resource_id=w.id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"name": name},
        )
        return _workflow_dict(w)


def create_task(
    ctx: PlatformContext,
    p: Principal,
    *,
    workflow_id: uuid.UUID,
    name: str,
    description: str | None = None,
    required_for_state: str | None = None,
    assignee_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Add a task to a workflow."""
    authorize(p, "workflow.task.complete")
    _ensure_internal(p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        w = s.get(Workflow, workflow_id)
        if w is None:
            raise WorkflowNotFoundError("workflow not found")
        task = WorkflowTask(
            tenant_id=p.tenant_id,
            workflow_id=w.id,
            name=name,
            description=description,
            required_for_state=required_for_state,
            assignee_id=assignee_id,
        )
        s.add(task)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            action="workflow.task.created",
            resource_kind="workflow",
            resource_id=w.id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"task_id": str(task.id), "name": name},
        )
        return _task_dict(task)


def complete_task(
    ctx: PlatformContext,
    p: Principal,
    workflow_id: uuid.UUID,
    task_id: uuid.UUID,
) -> dict[str, Any]:
    """Mark a task as completed on a workflow."""
    authorize(p, "workflow.task.complete")
    _ensure_internal(p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        w = s.get(Workflow, workflow_id)
        if w is None:
            raise WorkflowNotFoundError("workflow not found")
        task = s.execute(
            select(WorkflowTask).where(
                WorkflowTask.id == task_id,
                WorkflowTask.workflow_id == w.id,
            )
        ).scalar_one_or_none()
        if task is None:
            raise WorkflowNotFoundError("task not found in workflow")
        if task.status == "completed":
            raise TransitionError("task is already completed")
        task.status = "completed"
        task.completed_at = datetime.now(UTC)
        task.completed_by = p.user_id
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            action="workflow.task.completed",
            resource_kind="workflow",
            resource_id=w.id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"task_id": str(task.id)},
        )
        return _task_dict(task)


def trigger_transition(
    ctx: PlatformContext,
    p: Principal,
    workflow_id: uuid.UUID,
    target_state: str,
    task_ids: list[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """Trigger a validated state transition on a workflow."""
    authorize(p, "workflow.task.complete")
    _ensure_internal(p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        w = s.get(Workflow, workflow_id)
        if w is None:
            raise WorkflowNotFoundError("workflow not found")
        allowed = DEFAULT_TRANSITIONS.get(w.current_state, set())
        if target_state not in allowed:
            raise TransitionError(
                f"cannot transition workflow from '{w.current_state}' to '{target_state}'"
            )
        tasks = (
            s.execute(select(WorkflowTask).where(WorkflowTask.workflow_id == w.id)).scalars().all()
        )
        incomplete_required = [
            t.name
            for t in tasks
            if t.required_for_state == target_state and t.status != "completed"
        ]
        if incomplete_required:
            raise TransitionError(
                f"required tasks not completed for '{target_state}': {', '.join(incomplete_required)}"
            )
        if task_ids:
            completed_ids = {t.id for t in tasks if t.status == "completed"}
            missing = set(task_ids) - completed_ids
            if missing:
                raise TransitionError("specified prerequisite tasks are not completed")
        from_state = w.current_state
        w.current_state = target_state
        w.updated_at = datetime.now(UTC)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            action="workflow.transitioned",
            resource_kind="workflow",
            resource_id=w.id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"from_state": from_state, "to_state": target_state},
        )
        return {
            "id": str(w.id),
            "from_state": from_state,
            "to_state": target_state,
            "state": w.current_state,
            "success": True,
        }
