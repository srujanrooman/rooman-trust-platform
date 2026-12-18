"""AI action plans: propose -> human approve -> execute -> verify, with a tamper-proof ledger."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from trust.modules.trust_ai.plan_service import recover_stuck_plans
from trust.modules.trust_ai.tools import ToolDef
from trust.platform.context import build_context
from trust.shared.errors import Conflict
from trust.shared.settings import Settings

from tests.integration.conftest import Api

pytestmark = pytest.mark.integration


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str


def _envelope() -> dict[str, Any]:
    return {
        "understood": "Create a follow-up task for the vendor review.",
        "sources": [{"ref": "s1", "kind": "vendor", "record_id": str(uuid.uuid4())}],
        "verified": [{"text": "Vendor review is open.", "source_ref": "s1"}],
        "inferred": [
            {
                "text": "A follow-up is useful.",
                "basis": "Open review",
                "confidence": 0.6,
            }
        ],
        "recommendation": "Create the task.",
        "needs_human": ["Confirm the assignee."],
    }


def _plan_body(steps: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "title": "Follow up on vendor review",
        "goal": "Make sure the vendor review is not forgotten",
        "envelope": _envelope(),
        "steps": steps
        or [
            {
                "tool_key": "workflow.create_task",
                "args": {"title": "Follow up with vendor"},
                "rationale": "Keeps the review moving",
            }
        ],
    }


def _create(
    api: Api, headers: dict[str, str], body: dict[str, Any] | None = None
) -> dict[str, Any]:
    r = api.client.post("/api/v1/ai/plans", headers=headers, json=body or _plan_body())
    assert r.status_code == 201, r.text
    return r.json()


def _post(
    api: Api, headers: dict[str, str], path: str, json: dict[str, Any] | None = None
) -> Any:
    return api.client.post(path, headers=headers, json=json or {})


def _register(api: Api, tool: ToolDef) -> None:
    api.client.app.state.ai_tool_registry.register(tool)  # type: ignore[attr-defined]


# ----------------------------------------------------------------------------- proposing


def test_propose_does_not_execute_and_lists_registered_tools(api: Api) -> None:
    owner = api.signup("Plans Propose")
    plan = _create(api, owner.auth)
    assert plan["status"] == "proposed"
    assert plan["steps"][0]["status"] == "pending"
    assert plan["steps"][0]["tier"] == 3

    # Nothing was executed: no workflow task exists.
    tasks = api.client.get("/api/v1/workflow/tasks", headers=owner.auth).json()["items"]
    assert tasks == []

    tools = api.client.get("/api/v1/ai/tools", headers=owner.auth).json()["items"]
    assert [t["key"] for t in tools] == [
        "grc.suggest_mappings",
        "privacy.draft_dpia",
        "vendor.assess_risk",
        "workflow.create_task",
    ]


def test_unknown_and_high_tier_tools_are_rejected(api: Api) -> None:
    owner = api.signup("Plans Reject Tools")
    for key in ("contract.approve", "vault.reveal", "nope.nothing"):
        body = _plan_body([{"tool_key": key, "args": {}, "rationale": "try it"}])
        r = api.client.post("/api/v1/ai/plans", headers=owner.auth, json=body)
        assert r.status_code == 422, (key, r.text)


def test_registry_refuses_tier4_and_human_only_permissions() -> None:
    from trust.modules.trust_ai.tools import ToolRegistry, ToolRegistryError

    def _h(*_a: Any) -> dict[str, Any]:
        return {}

    reg = ToolRegistry()
    with pytest.raises(ToolRegistryError):
        reg.register(
            ToolDef("x.high", "d", 4, "document.write", _Args, _h, lambda *a: True)
        )
    with pytest.raises(ToolRegistryError):
        reg.register(
            ToolDef("x.approve", "d", 3, "contract.approve", _Args, _h, lambda *a: True)
        )


def test_bad_args_and_bad_envelope_are_rejected(api: Api) -> None:
    owner = api.signup("Plans Validation")
    bad_args = _plan_body(
        [{"tool_key": "workflow.create_task", "args": {"bogus": 1}, "rationale": "x"}]
    )
    assert (
        api.client.post(
            "/api/v1/ai/plans", headers=owner.auth, json=bad_args
        ).status_code
        == 422
    )

    body = _plan_body()
    body["envelope"]["verified"] = [{"text": "Claim", "source_ref": "missing"}]
    assert (
        api.client.post("/api/v1/ai/plans", headers=owner.auth, json=body).status_code
        == 422
    )

    body = _plan_body()
    body["envelope"]["surprise"] = "extra"
    assert (
        api.client.post("/api/v1/ai/plans", headers=owner.auth, json=body).status_code
        == 422
    )


def test_member_without_plan_permission_cannot_propose(api: Api) -> None:
    owner = api.signup("Plans Perm")
    employee = api.invite_and_accept(owner, ["employee"])
    r = api.client.post("/api/v1/ai/plans", headers=employee.auth, json=_plan_body())
    assert r.status_code == 403, r.text


# ----------------------------------------------------------------------------- lifecycle


def test_execute_requires_approval_then_runs_and_verifies(api: Api) -> None:
    owner = api.signup("Plans Run")
    plan = _create(api, owner.auth)
    pid = plan["id"]

    r = _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/execute")
    assert r.status_code == 409, r.text  # not approved yet

    r = _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/approve")
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text

    r = _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/execute")
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "verified"
    assert (
        done["steps"][0]["status"] == "succeeded"
        and done["steps"][0]["verified"] is True
    )
    assert done["envelope"]["outcome"]["status"] == "verified"

    tasks = api.client.get("/api/v1/workflow/tasks", headers=owner.auth).json()["items"]
    assert [t["title"] for t in tasks] == ["Follow up with vendor"]

    # Re-executing a finished plan never repeats the side effect.
    r = _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/execute")
    assert r.status_code == 409, r.text
    assert (
        len(
            api.client.get("/api/v1/workflow/tasks", headers=owner.auth).json()["items"]
        )
        == 1
    )

    detail = api.client.get(f"/api/v1/ai/plans/{pid}", headers=owner.auth).json()
    events = [e["event"] for e in detail["events"]]
    assert events[0] == "proposed" and "approved" in events
    assert events[-1] == "execution_finished" and "step_verified" in events


def test_reject_requires_reason_and_blocks_execution(api: Api) -> None:
    owner = api.signup("Plans Reject")
    pid = _create(api, owner.auth)["id"]
    assert (
        _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/reject", {}).status_code == 422
    )
    r = _post(
        api, owner.auth, f"/api/v1/ai/plans/{pid}/reject", {"reason": "not needed"}
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/execute").status_code == 409
    assert _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/approve").status_code == 409


def test_cancel_only_before_execution(api: Api) -> None:
    owner = api.signup("Plans Cancel")
    pid = _create(api, owner.auth)["id"]
    r = _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/cancel").status_code == 409


def test_proposer_without_decide_permission_cannot_approve(api: Api) -> None:
    owner = api.signup("Plans Decide")
    # procurement_manager may propose and decide; an employee may do neither.
    employee = api.invite_and_accept(owner, ["employee"])
    pid = _create(api, owner.auth)["id"]
    assert (
        _post(api, employee.auth, f"/api/v1/ai/plans/{pid}/approve").status_code == 403
    )
    assert (
        _post(api, employee.auth, f"/api/v1/ai/plans/{pid}/execute").status_code == 403
    )


def test_ai_principal_can_never_decide_or_execute() -> None:
    from trust.platform.authorization.policy import HUMAN_ONLY, Principal, authorize
    from trust.shared.errors import Forbidden

    assert "ai.plan.decide" in HUMAN_ONLY
    p = Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="ai",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"ai.plan.create", "ai.plan.read", "ai.plan.decide"}),
        is_platform_admin=False,
        correlation_id="t",
    )
    authorize(p, "ai.plan.create")
    with pytest.raises(Forbidden):
        authorize(p, "ai.plan.decide")


# ----------------------------------------------------------------------------- failures


def test_failed_step_skips_the_rest_and_ends_partial_then_retry_skips_done_steps(
    api: Api,
) -> None:
    owner = api.signup("Plans Partial")
    state = {"calls": 0, "fail": True}

    def _flaky(_ctx: Any, _p: Any, args: BaseModel) -> dict[str, Any]:
        state["calls"] += 1
        if state["fail"]:
            raise Conflict("downstream unavailable")
        return {"ok": True, "title": args.model_dump()["title"]}

    _register(
        api,
        ToolDef(
            key="test.flaky",
            description="test only",
            tier=2,
            permission="document.write",
            args_model=_Args,
            handler=_flaky,
            verify=lambda _c, _p, _a, res: bool(res.get("ok")),
        ),
    )
    steps = [
        {
            "tool_key": "workflow.create_task",
            "args": {"title": "First"},
            "rationale": "a",
        },
        {"tool_key": "test.flaky", "args": {"title": "x"}, "rationale": "b"},
        {
            "tool_key": "workflow.create_task",
            "args": {"title": "Third"},
            "rationale": "c",
        },
    ]
    pid = _create(api, owner.auth, _plan_body(steps))["id"]
    _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/approve")

    r = _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/execute")
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "partial"
    assert [s["status"] for s in done["steps"]] == ["succeeded", "failed", "skipped"]
    assert done["steps"][1]["error"] == "downstream unavailable"

    state["fail"] = False
    r = _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/execute")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "verified"
    titles = sorted(
        t["title"]
        for t in api.client.get("/api/v1/workflow/tasks", headers=owner.auth).json()[
            "items"
        ]
    )
    assert titles == ["First", "Third"]  # "First" was not duplicated by the retry


def test_unverified_step_is_reported_not_hidden(api: Api) -> None:
    owner = api.signup("Plans Unverified")
    _register(
        api,
        ToolDef(
            key="test.liar",
            description="test only",
            tier=2,
            permission="document.write",
            args_model=_Args,
            handler=lambda *_a: {"ok": True},
            verify=lambda *_a: False,
        ),
    )
    pid = _create(
        api,
        owner.auth,
        _plan_body(
            [{"tool_key": "test.liar", "args": {"title": "x"}, "rationale": "r"}]
        ),
    )["id"]
    _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/approve")
    done = _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/execute").json()
    assert done["status"] == "partial"
    assert (
        done["steps"][0]["status"] == "succeeded"
        and done["steps"][0]["verified"] is False
    )
    events = [
        e["event"]
        for e in api.client.get(f"/api/v1/ai/plans/{pid}", headers=owner.auth).json()[
            "events"
        ]
    ]
    assert "step_unverified" in events


def test_approver_lacking_the_tool_permission_cannot_use_a_plan_to_escalate(
    api: Api,
) -> None:
    """A plan runs with the approver's own rights; it never grants more."""
    owner = api.signup("Plans Escalation")
    _register(
        api,
        ToolDef(
            key="test.needs_audit_read",
            description="test only",
            tier=3,
            permission="audit.read",
            args_model=_Args,
            handler=lambda *_a: {"ok": True},
            verify=lambda *_a: True,
        ),
    )
    # procurement_manager can propose/decide but does not hold audit.read.
    officer = api.invite_and_accept(owner, ["procurement_manager"])
    pid = _create(
        api,
        officer.auth,
        _plan_body(
            [
                {
                    "tool_key": "test.needs_audit_read",
                    "args": {"title": "x"},
                    "rationale": "r",
                }
            ]
        ),
    )["id"]
    _post(api, officer.auth, f"/api/v1/ai/plans/{pid}/approve")
    done = _post(api, officer.auth, f"/api/v1/ai/plans/{pid}/execute").json()
    assert done["status"] == "failed"
    assert done["steps"][0]["status"] == "failed"


# ----------------------------------------------------------------------------- isolation


def test_plans_are_tenant_isolated(api: Api) -> None:
    a = api.signup("Plans Tenant A")
    b = api.signup("Plans Tenant B")
    pid = _create(api, a.auth)["id"]
    assert api.client.get(f"/api/v1/ai/plans/{pid}", headers=b.auth).status_code == 404
    assert _post(api, b.auth, f"/api/v1/ai/plans/{pid}/approve").status_code == 404
    assert api.client.get("/api/v1/ai/plans", headers=b.auth).json()["items"] == []
    assert api.client.get("/api/v1/ai/ledger", headers=b.auth).json()["items"] == []
    assert len(api.client.get("/api/v1/ai/ledger", headers=a.auth).json()["items"]) >= 1


def test_ledger_is_append_only_for_the_runtime_role(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    owner = api.signup("Plans Ledger")
    pid = _create(api, owner.auth)["id"]
    eng = databases.app
    with eng.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": owner.tenant_id}
        )
        with pytest.raises(Exception, match="permission denied"):
            c.execute(
                text("UPDATE ai_plan_event SET event = 'x' WHERE plan_id = :p"),
                {"p": pid},
            )
    with eng.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": owner.tenant_id}
        )
        with pytest.raises(Exception, match="permission denied"):
            c.execute(text("DELETE FROM ai_plan_event WHERE plan_id = :p"), {"p": pid})


# ------------------------------------------------------------------- crash recovery (issue 35)


def _plat_ctx(databases: Any) -> Any:
    return build_context(
        Settings(
            app_env="test",
            jwt_secret="test-secret-please-change-0123456789",
            vault_master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        ),
        databases.app,
    )


def _age_plan(databases: Any, plan_id: str, *, status: str, minutes: int) -> None:
    with databases.owner.begin() as c:
        c.execute(
            text(
                "UPDATE ai_plan SET status = :s, "
                "updated_at = now() - make_interval(mins => :m) WHERE id = :p"
            ),
            {"s": status, "m": minutes, "p": plan_id},
        )


def test_plan_orphaned_in_executing_is_recovered_to_partial_and_can_be_retried(
    api: Api,
    databases: Any,
) -> None:
    owner = api.signup("Plans Recover")
    pid = _create(api, owner.auth)["id"]
    _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/approve")
    # Simulate a runner that claimed the plan and was then killed.
    _age_plan(databases, pid, status="executing", minutes=60)

    # While it looks 'executing' nobody can run it again.
    assert _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/execute").status_code == 409

    ctx = _plat_ctx(databases)
    tid = uuid.UUID(owner.tenant_id)
    recovered = recover_stuck_plans(ctx, tid, timeout=timedelta(minutes=15))
    assert recovered == [uuid.UUID(pid)]

    plan = api.client.get(f"/api/v1/ai/plans/{pid}", headers=owner.auth).json()
    assert plan["status"] == "partial"
    ev = [e for e in plan["events"] if e["event"] == "plan_recovered"]
    assert len(ev) == 1 and ev[0]["actor_kind"] == "system"
    assert ev[0]["detail"]["pending_steps"] == [1]

    # Recovering again is a no-op, and the plan can now be retried to completion.
    assert recover_stuck_plans(ctx, tid, timeout=timedelta(minutes=15)) == []
    r = _post(api, owner.auth, f"/api/v1/ai/plans/{pid}/execute")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "verified"


def test_recovery_leaves_live_and_other_tenants_plans_alone(
    api: Api, databases: Any
) -> None:
    a = api.signup("Plans Recover A")
    b = api.signup("Plans Recover B")
    live = _create(api, a.auth)["id"]
    other = _create(api, b.auth)["id"]
    _post(api, a.auth, f"/api/v1/ai/plans/{live}/approve")
    _post(api, b.auth, f"/api/v1/ai/plans/{other}/approve")
    _age_plan(databases, live, status="executing", minutes=1)  # fresh heartbeat
    _age_plan(
        databases, other, status="executing", minutes=60
    )  # orphaned, but tenant B

    ctx = _plat_ctx(databases)
    assert (
        recover_stuck_plans(ctx, uuid.UUID(a.tenant_id), timeout=timedelta(minutes=15))
        == []
    )
    status_a = api.client.get(f"/api/v1/ai/plans/{live}", headers=a.auth).json()[
        "status"
    ]
    status_b = api.client.get(f"/api/v1/ai/plans/{other}", headers=b.auth).json()[
        "status"
    ]
    assert (status_a, status_b) == ("executing", "executing")

    assert recover_stuck_plans(
        ctx, uuid.UUID(b.tenant_id), timeout=timedelta(minutes=15)
    ) == [uuid.UUID(other)]
