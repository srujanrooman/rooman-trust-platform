"""Composition-layer registration of AI plan tools (wraps existing module services)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from trust.modules.privacy_compliance import dpia as privacy_dpia
from trust.modules.privacy_compliance import frameworks as grc_frameworks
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
    register_grc_tools(reg)
    register_privacy_tools(reg)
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


class SuggestMappingsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    framework_id: uuid.UUID


def _suggest_mappings(ctx: PlatformContext, p: Principal, args: BaseModel) -> dict[str, Any]:
    a = SuggestMappingsArgs.model_validate(args.model_dump())
    return grc_frameworks.suggest_mappings(ctx, p, a.framework_id)


def _verify_suggestions(
    ctx: PlatformContext, p: Principal, args: BaseModel, result: dict[str, Any]
) -> bool:
    """Read back: every created suggestion exists and is still unverified."""
    a = SuggestMappingsArgs.model_validate(args.model_dump())
    rows = {m["id"]: m for m in grc_frameworks.list_mappings(ctx, p, framework_id=a.framework_id)}
    return all(
        sid in rows and rows[sid]["status"] in ("suggested", "approved", "rejected")
        for sid in result.get("suggestion_ids", [])
    ) and len(result.get("suggestion_ids", [])) == result.get("created")


def register_grc_tools(reg: ToolRegistry) -> None:
    reg.register(
        ToolDef(
            key="grc.suggest_mappings",
            description=(
                "Suggest control-to-requirement mappings for a framework. Suggestions are "
                "unverified and never count as coverage until a human approves them."
            ),
            tier=2,
            permission="privacy.evidence.manage",
            args_model=SuggestMappingsArgs,
            handler=_suggest_mappings,
            verify=_verify_suggestions,
        )
    )


class DraftDpiaArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    processing_record_id: uuid.UUID


def _draft_dpia(ctx: PlatformContext, p: Principal, args: BaseModel) -> dict[str, Any]:
    a = DraftDpiaArgs.model_validate(args.model_dump())
    return privacy_dpia.create_dpia(
        ctx, p, processing_record_id=a.processing_record_id, origin="ai"
    )


def _verify_dpia(
    ctx: PlatformContext, p: Principal, args: BaseModel, result: dict[str, Any]
) -> bool:
    d = privacy_dpia.get_dpia(ctx, p, uuid.UUID(result["id"]))
    return d["status"] == "draft" and d["origin"] == "ai" and not d["risks"]


def register_privacy_tools(reg: ToolRegistry) -> None:
    reg.register(
        ToolDef(
            key="privacy.draft_dpia",
            description=(
                "Create an empty DPIA draft pre-filled with screening results. "
                "A person must complete the risks and conclusion, submit and approve it."
            ),
            tier=2,
            permission="privacy.dpia.manage",
            args_model=DraftDpiaArgs,
            handler=_draft_dpia,
            verify=_verify_dpia,
        )
    )
