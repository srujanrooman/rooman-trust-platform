"""Composition-layer registration of AI plan tools (wraps existing module services)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from trust.modules.trust_ai.tools import ToolDef, ToolRegistry
from trust.modules.vendors import service as vendor_service
from trust.modules.workflow import service as workflow_service
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext


class CreateTaskArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    assignee_id: uuid.UUID | None = None
    due_at: datetime | None = None


def _create_task(ctx: PlatformContext, p: Principal, args: BaseModel) -> dict[str, Any]:
    a = CreateTaskArgs.model_validate(args.model_dump())
    return workflow_service.create_task(
        ctx,
        p,
        title=a.title,
        description=a.description,
        assignee_id=a.assignee_id,
        due_at=a.due_at,
    )


def _verify_task(
    ctx: PlatformContext, p: Principal, args: BaseModel, result: dict[str, Any]
) -> bool:
    task = workflow_service.get_task(ctx, p, uuid.UUID(result["id"]))
    expected = str(args.model_dump()["title"]).strip()
    return bool(task["title"] == expected and task["status"] == "pending")


def build_tool_registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(
        ToolDef(
            key="workflow.create_task",
            description="Create a standalone workflow task (optionally assigned, with due date).",
            tier=3,
            permission="document.write",
            args_model=CreateTaskArgs,
            handler=_create_task,
            verify=_verify_task,
        )
    )
    register_vendor_tools(reg)
    return reg


class AssessRiskArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_id: uuid.UUID


def _assess_risk(ctx: PlatformContext, p: Principal, args: BaseModel) -> dict[str, Any]:
    a = AssessRiskArgs.model_validate(args.model_dump())
    return vendor_service.assess_risk(ctx, p, a.vendor_id)


def _verify_risk(
    ctx: PlatformContext, p: Principal, args: BaseModel, result: dict[str, Any]
) -> bool:
    score = result.get("score")
    return (
        isinstance(score, int)
        and 0 <= score <= 100
        and result.get("tier") in ("low", "medium", "high")
        and result.get("advisory") is True
    )


def register_vendor_tools(reg: ToolRegistry) -> None:
    reg.register(
        ToolDef(
            key="vendor.assess_risk",
            description=(
                "Run the advisory rule-based risk assessment for a vendor. "
                "Records an assessment only; it never sets the vendor's approved risk tier."
            ),
            tier=2,
            permission="vendor.verify",
            args_model=AssessRiskArgs,
            handler=_assess_risk,
            verify=_verify_risk,
        )
    )
