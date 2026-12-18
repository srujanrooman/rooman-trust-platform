"""Workflow service: standalone task lifecycle and state-machine orchestration."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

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
from trust.platform.tenancy.models import Membership
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100


def _now() -> datetime:
    return datetime.now(UTC)


def _page[Row](
    s: Session,
    stmt: Any,
    order_by: list[Any],
    limit: int,
    offset: int,
    view: Callable[[Row], dict[str, Any]],
) -> dict[str, Any]:
    """Run ``stmt`` as one bounded page: ``{items, total, limit, offset}``.

    ``limit`` is clamped to 1..MAX_PAGE_SIZE and ``offset`` to >= 0. Callers pass a total
    ordering (ending in ``id``) so consecutive pages never repeat or skip rows.
    """
    limit = max(1, min(limit, MAX_PAGE_SIZE))
    offset = max(0, offset)
    total = s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = s.scalars(stmt.order_by(*order_by).limit(limit).offset(offset)).all()
    return {
        "items": [view(r) for r in rows],
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }


def _audit(
    s: Session,
    p: Principal,
    action: str,
    task_id: uuid.UUID,
    metadata: dict[str, Any] | None = None,
) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        actor_kind=p.kind,
        action=action,
        resource_kind="workflow_task",
        resource_id=task_id,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=metadata or {},
    )


def _require_permission(p: Principal, perm: str) -> None:
    authorize(p, perm)


def _require_active_assignee(s: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    membership = s.scalar(
        select(Membership.id).where(
            Membership.tenant_id == tenant_id,
            Membership.user_id == user_id,
            Membership.status == "active",
            Membership.user_kind == "internal",
        )
    )
    if membership is None:
        raise NotFound("assignee not found")


def _task_view(d: WorkflowTask) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "tenant_id": str(d.tenant_id),
        "title": d.title,
        "description": d.description,
        "status": d.status,
        "assignee_id": str(d.assignee_id) if d.assignee_id else None,
        "assigner_id": str(d.assigner_id) if d.assigner_id else None,
        "due_at": d.due_at.isoformat() if d.due_at else None,
        "completed_at": d.completed_at.isoformat() if d.completed_at else None,
        "completed_by": str(d.completed_by) if d.completed_by else None,
        "created_by": str(d.created_by),
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        "is_overdue": bool(
            d.due_at and d.status not in ("completed", "rejected") and d.due_at < _now()
        ),
    }


def create_task(
    ctx: PlatformContext,
    p: Principal,
    *,
    title: str,
    description: str | None = None,
    assignee_id: uuid.UUID | None = None,
    due_at: datetime | None = None,
) -> dict[str, Any]:
    """Create a standalone workflow task. Requires document.write permission."""
    _require_permission(p, "document.write")
    clean_title = title.strip()
    if not clean_title:
        raise ValidationFailed("task title is required")
    if len(clean_title) > 200:
        raise ValidationFailed("task title must be at most 200 characters")
    if description is not None and len(description) > 5000:
        raise ValidationFailed("task description must be at most 5000 characters")

    if assignee_id is not None:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            _require_active_assignee(s, p.tenant_id, assignee_id)

    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        task = WorkflowTask(
            tenant_id=p.tenant_id,
            title=clean_title,
            description=description,
            status="pending",
            assignee_id=assignee_id,
            assigner_id=p.user_id,
            due_at=due_at,
            created_by=p.user_id,
            created_at=now,
            updated_at=now,
        )
        s.add(task)
        s.flush()
        task_id = task.id
        _audit(
            s,
            p,
            "workflow.task.created",
            task_id,
            {"title": clean_title, "assignee_id": str(assignee_id) if assignee_id else None},
        )
        return _task_view(task)


def list_tasks(
    ctx: PlatformContext,
    p: Principal,
    *,
    status: str | None = None,
    assignee_id: uuid.UUID | None = None,
    include_overdue: bool = False,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
) -> dict[str, Any]:
    """One page of standalone workflow tasks (newest first). Requires workflow.task.read permission."""
    _require_permission(p, "workflow.task.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(WorkflowTask).where(WorkflowTask.tenant_id == p.tenant_id)
        if status:
            stmt = stmt.where(WorkflowTask.status == status)
        if assignee_id is not None:
            stmt = stmt.where(WorkflowTask.assignee_id == assignee_id)
        return _page(
            s,
            stmt,
            [WorkflowTask.updated_at.desc(), WorkflowTask.id.asc()],
            limit,
            offset,
            _task_view,
        )


def get_task(ctx: PlatformContext, p: Principal, task_id: uuid.UUID) -> dict[str, Any]:
    """Get a single workflow task. Requires workflow.task.read permission."""
    _require_permission(p, "workflow.task.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        task = s.get(WorkflowTask, task_id)
        if task is None or task.tenant_id != p.tenant_id:
            raise NotFound("workflow task not found")
        return _task_view(task)


def assign_task(
    ctx: PlatformContext,
    p: Principal,
    task_id: uuid.UUID,
    *,
    assignee_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Assign or reassign a task. Requires document.write permission."""
    _require_permission(p, "document.write")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        task = s.get(WorkflowTask, task_id)
        if task is None or task.tenant_id != p.tenant_id:
            raise NotFound("workflow task not found")
        if task.status in ("completed", "rejected"):
            raise Conflict(f"cannot assign a {task.status} task")

        if assignee_id is not None:
            _require_active_assignee(s, p.tenant_id, assignee_id)

        previous_assignee = str(task.assignee_id) if task.assignee_id else None
        task.assignee_id = assignee_id
        task.assigner_id = p.user_id
        if assignee_id is not None and task.status == "pending":
            task.status = "in_progress"
        task.updated_at = _now()

        _audit(
            s,
            p,
            "workflow.task.assigned",
            task_id,
            {
                "previous_assignee": previous_assignee,
                "new_assignee": str(assignee_id) if assignee_id else None,
            },
        )
        return _task_view(task)


def complete_task(
    ctx: PlatformContext,
    p: Principal,
    task_id: uuid.UUID,
) -> dict[str, Any]:
    """Complete a task. Requires workflow.task.complete permission and task must be assigned to user."""
    _require_permission(p, "workflow.task.complete")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        task = s.get(WorkflowTask, task_id)
        if task is None or task.tenant_id != p.tenant_id:
            raise NotFound("workflow task not found")
        if task.status == "completed":
            raise Conflict("task is already completed")
        if task.status == "rejected":
            raise Conflict("cannot complete a rejected task")
        if task.assignee_id != p.user_id:
            raise Forbidden("only the assigned user can complete this task")

        task.status = "completed"
        task.completed_at = _now()
        task.completed_by = p.user_id
        task.updated_at = task.completed_at

        _audit(
            s,
            p,
            "workflow.task.completed",
            task_id,
            {"assignee_id": str(task.assignee_id) if task.assignee_id else None},
        )
        return _task_view(task)


def reject_task(
    ctx: PlatformContext,
    p: Principal,
    task_id: uuid.UUID,
) -> dict[str, Any]:
    """Reject a task. Requires workflow.task.complete permission and task must be assigned to user."""
    _require_permission(p, "workflow.task.complete")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        task = s.get(WorkflowTask, task_id)
        if task is None or task.tenant_id != p.tenant_id:
            raise NotFound("workflow task not found")
        if task.status == "completed":
            raise Conflict("task is already completed")
        if task.status == "rejected":
            raise Conflict("task is already rejected")
        if task.assignee_id != p.user_id:
            raise Forbidden("only the assigned user can reject this task")

        task.status = "rejected"
        task.completed_at = _now()
        task.completed_by = p.user_id
        task.updated_at = task.completed_at

        _audit(
            s,
            p,
            "workflow.task.rejected",
            task_id,
            {"assignee_id": str(task.assignee_id) if task.assignee_id else None},
        )
        return _task_view(task)


def get_overdue_tasks(
    ctx: PlatformContext,
    p: Principal,
    *,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
) -> dict[str, Any]:
    """One page of tasks whose due_at has passed and are not completed/rejected (oldest due first)."""
    _require_permission(p, "workflow.task.read")
    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(WorkflowTask).where(
            WorkflowTask.tenant_id == p.tenant_id,
            WorkflowTask.due_at.is_not(None),
            WorkflowTask.due_at < now,
            WorkflowTask.status.not_in(("completed", "rejected")),
        )
        return _page(
            s, stmt, [WorkflowTask.due_at.asc(), WorkflowTask.id.asc()], limit, offset, _task_view
        )


# ------------------------------------------------------------------ State-machine workflows


def _ensure_internal(p: Principal) -> None:
    if p.user_kind == "external":
        raise WorkflowPermissionError("external users cannot manage internal workflows")


def _task_dict(t: WorkflowTask) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "workflow_id": str(t.workflow_id) if t.workflow_id else None,
        "name": t.name or t.title,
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


def list_workflows(
    ctx: PlatformContext,
    p: Principal,
    *,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
) -> dict[str, Any]:
    """One page of workflows belonging to the caller's tenant (newest first)."""
    authorize(p, "workflow.task.complete")
    _ensure_internal(p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        return _page(
            s,
            select(Workflow),
            [Workflow.created_at.desc(), Workflow.id.asc()],
            limit,
            offset,
            _workflow_dict,
        )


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


def create_workflow_task(
    ctx: PlatformContext,
    p: Principal,
    *,
    workflow_id: uuid.UUID,
    name: str,
    description: str | None = None,
    required_for_state: str | None = None,
    assignee_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Add a task to a workflow state machine."""
    authorize(p, "workflow.task.complete")
    _ensure_internal(p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        w = s.get(Workflow, workflow_id)
        if w is None:
            raise WorkflowNotFoundError("workflow not found")
        task = WorkflowTask(
            tenant_id=p.tenant_id,
            workflow_id=w.id,
            title=name.strip()[:200],
            name=name,
            description=description,
            required_for_state=required_for_state,
            assignee_id=assignee_id,
            created_by=p.user_id,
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


def complete_workflow_task(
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
        task.completed_at = _now()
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
            t.name or t.title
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
        w.updated_at = _now()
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
