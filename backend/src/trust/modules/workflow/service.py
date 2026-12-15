"""Workflow task service — tenant-scoped task lifecycle with deadlines and audit."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.workflow.models import WorkflowTask
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.tenancy.models import Membership
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed


def _now() -> datetime:
    return datetime.now(UTC)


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
    """Create a workflow task. Requires document.write permission."""
    _require_permission(p, "document.write")
    clean_title = title.strip()
    if not clean_title:
        raise ValidationFailed("task title is required")
    if len(clean_title) > 200:
        raise ValidationFailed("task title must be at most 200 characters")
    if description is not None and len(description) > 5000:
        raise ValidationFailed("task description must be at most 5000 characters")

    # Validate assignee exists in same tenant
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
) -> list[dict[str, Any]]:
    """List workflow tasks for the tenant. Requires document.read permission."""
    _require_permission(p, "document.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(WorkflowTask).where(WorkflowTask.tenant_id == p.tenant_id)
        if status:
            stmt = stmt.where(WorkflowTask.status == status)
        if assignee_id is not None:
            stmt = stmt.where(WorkflowTask.assignee_id == assignee_id)
        stmt = stmt.order_by(WorkflowTask.updated_at.desc())
        tasks = s.scalars(stmt).all()
        return [_task_view(t) for t in tasks]


def get_task(ctx: PlatformContext, p: Principal, task_id: uuid.UUID) -> dict[str, Any]:
    """Get a single workflow task. Requires document.read permission."""
    _require_permission(p, "document.read")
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

        # Validate assignee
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


def get_overdue_tasks(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    """Return tasks whose due_at has passed and are not completed/rejected."""
    _require_permission(p, "document.read")
    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = (
            select(WorkflowTask)
            .where(
                WorkflowTask.tenant_id == p.tenant_id,
                WorkflowTask.due_at.is_not(None),
                WorkflowTask.due_at < now,
                WorkflowTask.status.not_in(("completed", "rejected")),
            )
            .order_by(WorkflowTask.due_at.asc())
        )
        tasks = s.scalars(stmt).all()
        return [_task_view(t) for t in tasks]
