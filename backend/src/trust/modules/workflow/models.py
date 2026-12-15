"""SQLAlchemy models and state-machine primitives for the Workflow module."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.platform.authorization.policy import Principal
from trust.shared.db import Base
from trust.shared.errors import Conflict, DomainError, Forbidden, NotFound

DEFAULT_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"in_review", "cancelled"},
    "in_review": {"approved", "rejected", "draft"},
    "approved": {"completed"},
    "rejected": {"draft", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


class WorkflowError(DomainError):
    """Base exception for workflow domain errors."""

    status = 400
    code = "WORKFLOW_ERROR"
    title = "Workflow error"


class WorkflowNotFoundError(NotFound):
    """Raised when a workflow or task cannot be found in the tenant."""

    code = "WORKFLOW_NOT_FOUND"
    title = "Workflow not found"


class WorkflowPermissionError(Forbidden):
    """Raised when a principal lacks permission to perform a workflow action."""

    code = "WORKFLOW_FORBIDDEN"
    title = "Workflow access denied"


class TransitionError(Conflict):
    """Raised when a transition is not valid in the current state."""

    code = "WORKFLOW_INVALID_TRANSITION"
    title = "Invalid workflow transition"


class Task:
    """In-memory task helper for state-machine evaluation."""

    def __init__(
        self,
        id: uuid.UUID,
        name: str,
        description: str | None = None,
        assignee: Principal | None = None,
        due_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.id = id
        self.name = name
        self.description = description
        self.assignee = assignee
        self.due_at = due_at
        self.metadata = metadata or {}
        self.completed_at: datetime | None = None
        self.completed_by: uuid.UUID | None = None

    def mark_completed(self, completed_by: uuid.UUID) -> None:
        self.completed_at = datetime.now(UTC)
        self.completed_by = completed_by


class Transition:
    """A transition between states in a state machine."""

    def __init__(
        self,
        id: str,
        name: str,
        source_state: str,
        target_state: str,
        required_tasks: list[uuid.UUID] | None = None,
        allowed_roles: list[str] | None = None,
        guard: Callable[[Principal], bool] | None = None,
    ) -> None:
        self.id = id
        self.name = name
        self.source_state = source_state
        self.target_state = target_state
        self.required_tasks = required_tasks or []
        self.allowed_roles = allowed_roles or []
        self.guard = guard

    def can_execute(self, principal: Principal, completed_task_ids: set[uuid.UUID]) -> bool:
        """Check if a principal can execute this transition."""
        if self.allowed_roles:
            role_keys = set(getattr(principal, "role_keys", ()))
            if not (set(self.allowed_roles) & (role_keys | principal.permissions)):
                return False
        if self.guard and not self.guard(principal):
            return False
        return not (self.required_tasks and (set(self.required_tasks) - completed_task_ids))


class StateMachine:
    """Generic state machine helper."""

    def __init__(self, name: str, initial_state: str = "draft") -> None:
        self.name = name
        self.current_state = initial_state
        self.transitions: dict[str, list[Transition]] = {}
        self.completed_tasks: set[uuid.UUID] = set()
        self.metadata: dict[str, Any] = {}

    def add_transition(self, transition: Transition) -> None:
        self.transitions.setdefault(transition.source_state, []).append(transition)

    def can_transition(
        self,
        target_state: str,
        principal: Principal,
        task_ids: set[uuid.UUID] | None = None,
    ) -> bool:
        task_ids = task_ids or set()
        for transition in self.transitions.get(self.current_state, []):
            if transition.target_state == target_state and transition.can_execute(
                principal, task_ids
            ):
                return True
        return False


class Workflow(Base):
    """Concrete workflow instance tied to a contract or form."""

    __tablename__ = "workflow"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenant.id"), nullable=False
    )
    contract_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    form_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_state: Mapped[str] = mapped_column(String(50), nullable=False, default="draft")
    transitions_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "contract_id", name="uq_workflow_tenant_contract"),
        UniqueConstraint("tenant_id", "form_id", name="uq_workflow_tenant_form"),
    )


class WorkflowTask(Base):
    """Persistent task belonging to a workflow instance."""

    __tablename__ = "workflow_task"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenant.id"), nullable=False
    )
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    required_for_state: Mapped[str | None] = mapped_column(String(50), nullable=True)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
