"""AI action plans: propose -> human approve -> execute under the approver -> verify.

Guarantees (slice 1):
* An AI (or human) proposes a plan with a validated transparency envelope; nothing executes.
* Only a *human* holding ``ai.plan.decide`` can approve, reject or execute.
* Steps run as the approving human's Principal, so every tool re-checks that human's own
  permissions and tenant scope; the plan never widens access.
* Only registered tier 2-3 tools can appear in a plan; tier 4/5 actions are unrepresentable.
* Every transition is written to an append-only ledger and the audit trail.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.trust_ai.plan_models import (
    AiPlan,
    AiPlanEvent,
    AiPlanStep,
    TransparencyEnvelope,
)
from trust.modules.trust_ai.tools import ToolRegistry
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, DomainError, NotFound, ValidationFailed

log = logging.getLogger(__name__)

MAX_STEPS = 20
EXECUTABLE = ("approved", "partial", "failed")


def _now() -> datetime:
    return datetime.now(UTC)


def _event(
    s: Session,
    plan: AiPlan,
    p: Principal,
    event: str,
    *,
    step_id: uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    s.add(
        AiPlanEvent(
            tenant_id=plan.tenant_id,
            plan_id=plan.id,
            step_id=step_id,
            event=event,
            actor_kind=p.kind,
            actor_id=p.user_id,
            detail=detail or {},
        )
    )
    record_tenant_event(
        s,
        tenant_id=plan.tenant_id,
        actor_id=p.user_id,
        actor_kind=p.kind,
        action=f"ai.plan.{event}",
        resource_kind="ai_plan",
        resource_id=plan.id,
        outcome="failure" if event.endswith("failed") else "success",
        correlation_id=p.correlation_id,
        metadata={"step_id": str(step_id)} if step_id else None,
    )


def _step_view(st: AiPlanStep) -> dict[str, Any]:
    return {
        "id": str(st.id),
        "seq": st.seq,
        "tool_key": st.tool_key,
        "tier": st.tier,
        "args": st.args,
        "rationale": st.rationale,
        "status": st.status,
        "result": st.result,
        "error": st.error,
        "verified": st.verified,
        "executed_at": st.executed_at.isoformat() if st.executed_at else None,
    }


def _plan_view(
    plan: AiPlan, steps: list[AiPlanStep], events: list[AiPlanEvent] | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(plan.id),
        "title": plan.title,
        "goal": plan.goal,
        "status": plan.status,
        "proposed_by_kind": plan.proposed_by_kind,
        "agent_key": plan.agent_key,
        "requested_by": str(plan.requested_by),
        "decided_by": str(plan.decided_by) if plan.decided_by else None,
        "decided_at": plan.decided_at.isoformat() if plan.decided_at else None,
        "decision_reason": plan.decision_reason,
        "source_job_id": str(plan.source_job_id) if plan.source_job_id else None,
        "envelope": plan.envelope,
        "created_at": plan.created_at.isoformat() if plan.created_at else None,
        "updated_at": plan.updated_at.isoformat() if plan.updated_at else None,
        "steps": [_step_view(x) for x in steps],
    }
    if events is not None:
        out["events"] = [
            {
                "id": str(e.id),
                "event": e.event,
                "actor_kind": e.actor_kind,
                "actor_id": str(e.actor_id) if e.actor_id else None,
                "step_id": str(e.step_id) if e.step_id else None,
                "detail": e.detail,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in events
        ]
    return out


def _load(s: Session, p: Principal, plan_id: uuid.UUID, *, lock: bool = False) -> AiPlan:
    stmt = select(AiPlan).where(AiPlan.id == plan_id, AiPlan.tenant_id == p.tenant_id)
    if lock:
        stmt = stmt.with_for_update()
    plan = s.scalar(stmt)
    if plan is None:
        raise NotFound("plan not found")
    return plan


def _steps(s: Session, plan_id: uuid.UUID) -> list[AiPlanStep]:
    return list(
        s.scalars(select(AiPlanStep).where(AiPlanStep.plan_id == plan_id).order_by(AiPlanStep.seq))
    )


def create_plan(
    ctx: PlatformContext,
    p: Principal,
    registry: ToolRegistry,
    *,
    title: str,
    goal: str,
    envelope: dict[str, Any],
    steps: list[dict[str, Any]],
    agent_key: str | None = None,
    source_job_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    authorize(p, "ai.plan.create")
    title = title.strip()
    if not title or len(title) > 200:
        raise ValidationFailed("title is required (max 200 characters)")
    if not goal.strip():
        raise ValidationFailed("goal is required")
    if not 1 <= len(steps) <= MAX_STEPS:
        raise ValidationFailed(f"a plan needs between 1 and {MAX_STEPS} steps")
    try:
        env = TransparencyEnvelope.model_validate(envelope)
    except ValidationError as exc:
        raise ValidationFailed(
            "invalid transparency envelope",
            errors=exc.errors(include_url=False, include_context=False, include_input=False),
        ) from exc  # noqa: E501

    prepared: list[tuple[str, int, dict[str, Any], str]] = []
    for i, raw in enumerate(steps, start=1):
        key = str(raw.get("tool_key", ""))
        tool = registry.get(key)
        if tool is None:
            raise ValidationFailed(f"step {i}: unknown or non-agent-executable tool '{key}'")
        rationale = str(raw.get("rationale", "")).strip()
        if not rationale or len(rationale) > 1000:
            raise ValidationFailed(f"step {i}: rationale is required (max 1000 characters)")
        try:
            parsed = tool.args_model.model_validate(raw.get("args", {}))
        except ValidationError as exc:
            raise ValidationFailed(f"step {i}: invalid arguments for '{key}'") from exc
        prepared.append((key, tool.tier, parsed.model_dump(mode="json"), rationale))

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = AiPlan(
            tenant_id=p.tenant_id,
            title=title,
            goal=goal.strip(),
            status="proposed",
            proposed_by_kind="ai" if (p.kind == "ai" or agent_key) else "human",
            agent_key=agent_key,
            requested_by=p.user_id,
            source_job_id=source_job_id,
            envelope=env.model_dump(mode="json"),
            correlation_id=p.correlation_id,
            created_at=_now(),
            updated_at=_now(),
        )
        s.add(plan)
        s.flush()
        rows = []
        for seq, (key, tier, args, rationale) in enumerate(prepared, start=1):
            row = AiPlanStep(
                tenant_id=p.tenant_id,
                plan_id=plan.id,
                seq=seq,
                tool_key=key,
                tier=tier,
                args=args,
                rationale=rationale,
                status="pending",
            )
            s.add(row)
            rows.append(row)
        s.flush()
        _event(s, plan, p, "proposed", detail={"steps": len(rows), "agent_key": agent_key})
        return _plan_view(plan, rows)


def get_plan(ctx: PlatformContext, p: Principal, plan_id: uuid.UUID) -> dict[str, Any]:
    authorize(p, "ai.plan.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = _load(s, p, plan_id)
        events = list(
            s.scalars(
                select(AiPlanEvent)
                .where(AiPlanEvent.plan_id == plan.id)
                .order_by(AiPlanEvent.created_at, AiPlanEvent.id)
            )
        )
        return _plan_view(plan, _steps(s, plan.id), events)


def list_plans(
    ctx: PlatformContext, p: Principal, *, status: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    authorize(p, "ai.plan.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(AiPlan).where(AiPlan.tenant_id == p.tenant_id)
        if status:
            stmt = stmt.where(AiPlan.status == status)
        plans = s.scalars(stmt.order_by(AiPlan.created_at.desc()).limit(min(max(limit, 1), 100)))
        return [_plan_view(x, _steps(s, x.id)) for x in plans]


def list_ledger(ctx: PlatformContext, p: Principal, *, limit: int = 100) -> list[dict[str, Any]]:
    authorize(p, "ai.plan.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(AiPlanEvent)
            .where(AiPlanEvent.tenant_id == p.tenant_id)
            .order_by(AiPlanEvent.created_at.desc(), AiPlanEvent.id.desc())
            .limit(min(max(limit, 1), 500))
        )
        return [
            {
                "id": str(e.id),
                "plan_id": str(e.plan_id),
                "step_id": str(e.step_id) if e.step_id else None,
                "event": e.event,
                "actor_kind": e.actor_kind,
                "actor_id": str(e.actor_id) if e.actor_id else None,
                "detail": e.detail,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in rows
        ]


def _decide(
    ctx: PlatformContext,
    p: Principal,
    plan_id: uuid.UUID,
    *,
    decision: str,
    reason: str | None,
) -> dict[str, Any]:
    authorize(p, "ai.plan.decide")
    if decision == "rejected" and not (reason and reason.strip()):
        raise ValidationFailed("a reason is required to reject a plan")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = _load(s, p, plan_id, lock=True)
        if plan.status != "proposed":
            raise Conflict(f"plan is {plan.status}; only a proposed plan can be decided")
        plan.status = decision
        plan.decided_by = p.user_id
        plan.decided_at = _now()
        plan.decision_reason = reason.strip() if reason else None
        plan.updated_at = _now()
        _event(s, plan, p, decision, detail={"reason": plan.decision_reason})
        return _plan_view(plan, _steps(s, plan.id))


def approve_plan(
    ctx: PlatformContext, p: Principal, plan_id: uuid.UUID, *, reason: str | None = None
) -> dict[str, Any]:
    return _decide(ctx, p, plan_id, decision="approved", reason=reason)


def reject_plan(
    ctx: PlatformContext, p: Principal, plan_id: uuid.UUID, *, reason: str
) -> dict[str, Any]:
    return _decide(ctx, p, plan_id, decision="rejected", reason=reason)


def cancel_plan(ctx: PlatformContext, p: Principal, plan_id: uuid.UUID) -> dict[str, Any]:
    authorize(p, "ai.plan.create")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = _load(s, p, plan_id, lock=True)
        if plan.status not in ("proposed", "approved"):
            raise Conflict(f"plan is {plan.status} and can no longer be cancelled")
        plan.status = "cancelled"
        plan.updated_at = _now()
        _event(s, plan, p, "cancelled")
        return _plan_view(plan, _steps(s, plan.id))


def _short(msg: str) -> str:
    return msg if len(msg) <= 1000 else msg[:997] + "..."


def execute_plan(
    ctx: PlatformContext, p: Principal, registry: ToolRegistry, plan_id: uuid.UUID
) -> dict[str, Any]:
    """Run an approved plan step by step as the approving human, then verify each step."""
    authorize(p, "ai.plan.decide")

    # Claim the plan atomically so two callers can never run it concurrently.
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = _load(s, p, plan_id, lock=True)
        if plan.status not in EXECUTABLE:
            raise Conflict(f"plan is {plan.status}; only an approved plan can be executed")
        retry = plan.status != "approved"
        plan.status = "executing"
        plan.updated_at = _now()
        _event(s, plan, p, "execution_started", detail={"retry": retry})
        pending_ids = [x.id for x in _steps(s, plan.id)]

    blocked = False
    for step_id in pending_ids:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            st = s.get(AiPlanStep, step_id)
            plan = _load(s, p, plan_id)
            assert st is not None
            tool = registry.get(st.tool_key)
            if st.status == "succeeded" and st.verified:
                continue
            plan.updated_at = _now()  # heartbeat: proves the runner is still alive
            if blocked:
                st.status = "skipped"
                _event(s, plan, p, "step_skipped", step_id=st.id)
                continue
            tool_key, args, already_ok, prior = (
                st.tool_key,
                dict(st.args),
                st.status == "succeeded",
                st.result,
            )

        if tool is None:
            _finish_step(
                ctx, p, plan_id, step_id, ok=False, error=f"tool '{tool_key}' is not registered"
            )
            blocked = True
            continue

        parsed = tool.args_model.model_validate(args)
        result: dict[str, Any] | None = prior if already_ok else None
        if not already_ok:
            try:
                authorize(p, tool.permission)
                result = tool.handler(ctx, p, parsed)
            except DomainError as exc:
                _finish_step(
                    ctx, p, plan_id, step_id, ok=False, error=_short(str(exc) or type(exc).__name__)
                )
                blocked = True
                continue
            except Exception:  # noqa: BLE001 - a tool bug must not crash the plan runner
                log.exception("ai plan tool %s crashed", tool_key)
                _finish_step(
                    ctx, p, plan_id, step_id, ok=False, error="internal error while executing step"
                )
                blocked = True
                continue

        assert result is not None
        try:
            verified = bool(tool.verify(ctx, p, parsed, result))
        except Exception:  # noqa: BLE001
            log.exception("ai plan verifier %s crashed", tool_key)
            verified = False
        _finish_step(ctx, p, plan_id, step_id, ok=True, result=result, verified=verified)
        if not verified:
            blocked = True

    return _conclude(ctx, p, plan_id)


def _finish_step(
    ctx: PlatformContext,
    p: Principal,
    plan_id: uuid.UUID,
    step_id: uuid.UUID,
    *,
    ok: bool,
    error: str | None = None,
    result: dict[str, Any] | None = None,
    verified: bool = False,
) -> None:
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        st = s.get(AiPlanStep, step_id)
        plan = _load(s, p, plan_id)
        assert st is not None
        st.executed_at = _now()
        plan.updated_at = st.executed_at  # heartbeat
        if ok:
            st.status = "succeeded"
            st.result = result
            st.error = None
            st.verified = verified
            _event(s, plan, p, "step_succeeded", step_id=st.id)
            _event(s, plan, p, "step_verified" if verified else "step_unverified", step_id=st.id)
        else:
            st.status = "failed"
            st.error = error
            _event(s, plan, p, "step_failed", step_id=st.id, detail={"error": error})


def _conclude(ctx: PlatformContext, p: Principal, plan_id: uuid.UUID) -> dict[str, Any]:
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = _load(s, p, plan_id, lock=True)
        steps = _steps(s, plan.id)
        ok = [x for x in steps if x.status == "succeeded" and x.verified]
        if len(ok) == len(steps):
            final = "verified"
        elif any(x.status == "succeeded" for x in steps):
            final = "partial"
        else:
            final = "failed"
        plan.status = final
        plan.updated_at = _now()
        env = dict(plan.envelope)
        env["outcome"] = {
            "status": final,
            "steps": [
                {"seq": x.seq, "tool_key": x.tool_key, "status": x.status, "verified": x.verified}
                for x in steps
            ],
        }
        plan.envelope = env
        _event(s, plan, p, "execution_finished", detail={"status": final})
        return _plan_view(plan, steps)


DEFAULT_EXECUTION_TIMEOUT = timedelta(minutes=15)


def recover_stuck_plans(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    *,
    now: datetime | None = None,
    timeout: timedelta = DEFAULT_EXECUTION_TIMEOUT,
) -> list[uuid.UUID]:
    """Release plans left 'executing' by a crashed or killed runner (issue 35).

    A running plan refreshes ``updated_at`` as each step starts and finishes, so a plan whose
    heartbeat is older than ``timeout`` has no live runner. It moves to 'partial' so it shows
    up for review and can be retried; the retry skips steps that already succeeded and were
    verified. A step that was mid-flight when the runner died is still 'pending' and will run
    again on retry, so the ledger names it for the reviewer to check first.
    """
    cutoff = (now or _now()) - timeout
    recovered: list[uuid.UUID] = []
    with tenant_session(tenant_id, ctx.engine) as s:
        stuck = list(
            s.execute(
                select(AiPlan)
                .where(
                    AiPlan.tenant_id == tenant_id,
                    AiPlan.status == "executing",
                    AiPlan.updated_at < cutoff,
                )
                .order_by(AiPlan.updated_at, AiPlan.id)
                .with_for_update(skip_locked=True)
            ).scalars()
        )
        for plan in stuck:
            steps = _steps(s, plan.id)
            pending = [x for x in steps if x.status == "pending"]
            plan.status = "partial"
            plan.updated_at = now or _now()
            detail: dict[str, Any] = {
                "reason": "runner stopped heartbeating",
                "timeout_seconds": int(timeout.total_seconds()),
                "pending_steps": [x.seq for x in pending],
                "check_first_seq": pending[0].seq if pending else None,
            }
            s.add(
                AiPlanEvent(
                    tenant_id=plan.tenant_id,
                    plan_id=plan.id,
                    step_id=None,
                    event="plan_recovered",
                    actor_kind="system",
                    actor_id=None,
                    detail=detail,
                )
            )
            record_tenant_event(
                s,
                tenant_id=plan.tenant_id,
                actor_id=None,
                actor_kind="system",
                action="ai.plan.plan_recovered",
                resource_kind="ai_plan",
                resource_id=plan.id,
                outcome="success",
                correlation_id=f"plan-recovery-{plan.id}",
                metadata=None,
            )
            recovered.append(plan.id)
    return recovered
