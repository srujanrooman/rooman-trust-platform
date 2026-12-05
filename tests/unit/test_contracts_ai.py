"""Unit tests for Step 18.5 Contracts AI tasks, finding schemas, authorization, and apply guards."""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from trust.modules.contracts.ai_adapter import apply_contract_ai_result
from trust.modules.contracts.analysis import RuleBasedContractAnalyzer
from trust.modules.contracts.doc_access import (
    DocumentNotReleased,
    authorize_and_get_contract_document,
)
from trust.modules.contracts.models import Contract, ContractClause, ContractVersion
from trust.modules.trust_ai.gateway import AIGateway, validate_model_output
from trust.modules.trust_ai.models import AiJob, AiResult
from trust.modules.trust_ai.providers import ModelResponse
from trust.modules.trust_ai.tasks import TASK_FINDING_MODELS, TASK_REGISTRY
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.ai_ports import ActorSnapshot, ApplyResultPort
from trust.shared.errors import Conflict, Forbidden, ValidationFailed


def _actor(
    *,
    user_kind: str = "internal",
    vendor_id: uuid.UUID | None = None,
    permissions: frozenset[str] = frozenset({"contract.read", "contract.edit"}),
) -> ActorSnapshot:
    return ActorSnapshot(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        kind="human",
        user_kind=user_kind,
        vendor_id=vendor_id,
        permissions=permissions,
    )


def _resp(payload: dict[str, Any]) -> ModelResponse:
    return ModelResponse(
        "mock", "m1", "1", json.dumps(payload), payload, 10, 10, 5, Decimal(0)
    )


class _FakeSession:
    def __init__(
        self, objects: dict[tuple[type[Any], uuid.UUID], Any] | None = None
    ) -> None:
        self._objects: dict[tuple[type[Any], uuid.UUID], Any] = dict(objects or {})
        self.added: list[Any] = []
        self.flushed = False

    def get(self, model: type[Any], obj_id: uuid.UUID) -> Any:
        return self._objects.get((model, obj_id))

    def add(self, obj: Any) -> None:
        self.added.append(obj)
        if hasattr(obj, "id") and getattr(obj, "id", None) is None:
            obj.id = uuid.uuid4()

    def flush(self) -> None:
        self.flushed = True

    def execute(self, stmt: Any) -> Any:
        m = MagicMock()
        m.scalar_one_or_none.return_value = None
        return m


def test_contracts_ai_tasks_registered_with_expected_policies() -> None:
    expected = {
        "contract_clause_identification": (
            True,
            False,
            True,
            ("task_key", "findings", "citations", "confidence"),
        ),
        "contract_comparison": (
            True,
            False,
            True,
            ("task_key", "summary", "findings", "citations", "confidence"),
        ),
        "contract_metadata_extraction": (
            True,
            False,
            True,
            ("task_key", "findings", "citations", "confidence"),
        ),
        "contract_obligation_extraction": (
            True,
            False,
            True,
            ("task_key", "findings", "citations", "confidence"),
        ),
        "contract_summary": (
            True,
            False,
            True,
            ("task_key", "summary", "findings", "citations", "confidence"),
        ),
        "contract_risk_summary": (
            True,
            False,
            True,
            ("task_key", "summary", "findings", "citations", "confidence"),
        ),
    }
    contract_tasks = {
        k for k, v in TASK_REGISTRY.items() if v.subject_module == "contracts"
    }
    assert contract_tasks == set(expected)
    assert "contract_compliance_check" not in TASK_REGISTRY
    assert "contract_compliance_check" not in TASK_FINDING_MODELS

    for key, (allow_cloud, ext_allowed, req_review, req_keys) in expected.items():
        t = TASK_REGISTRY[key]
        assert t.subject_kind == "contract"
        assert t.allow_cloud is allow_cloud
        assert t.external_allowed is ext_allowed
        assert t.requires_human_review is req_review
        assert t.requires_document_citations is True
        assert t.required_output_keys == req_keys
        assert key in TASK_FINDING_MODELS


def test_contracts_finding_schemas_and_citation_policy() -> None:
    doc_id = str(uuid.uuid4())
    tpl_id = str(uuid.uuid4())
    baseline_refs = [
        {
            "kind": "template",
            "id": tpl_id,
            "version_no": 1,
            "status": "approved",
            "body_sha256": "abc",
        }
    ]
    cit = [{"source_document_id": doc_id, "page_no": 1}]

    valid_cases: list[tuple[str, dict[str, Any], list[dict[str, Any]] | None]] = [
        (
            "contract_clause_identification",
            {
                "task_key": "contract_clause_identification",
                "findings": [
                    {
                        "kind": "identified_clause",
                        "clause_type": "confidentiality",
                        "title": "Mutual Confidentiality",
                        "body": "Both parties shall keep confidential information secret.",
                        "detail": "Standard confidentiality clause found on page 1.",
                        "evidence": "Both parties shall keep confidential information secret.",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": cit,
                "confidence": 0.91,
            },
            None,
        ),
        (
            "contract_comparison",
            {
                "task_key": "contract_comparison",
                "summary": "One deviation from approved template.",
                "findings": [
                    {
                        "kind": "deviation",
                        "clause_type": "liability",
                        "severity": "high",
                        "detail": "Liability cap is uncapped vs 12 months fees.",
                        "evidence": "Vendor liability shall be unlimited.",
                        "baseline_kind": "template",
                        "baseline_id": tpl_id,
                        "baseline_version_no": 1,
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": cit,
                "confidence": 0.88,
            },
            baseline_refs,
        ),
        (
            "contract_metadata_extraction",
            {
                "task_key": "contract_metadata_extraction",
                "findings": [
                    {
                        "kind": "effective_date",
                        "field": "start_on",
                        "value": "2026-01-01",
                        "evidence": "Effective as of 2026-01-01.",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": cit,
                "confidence": 0.95,
            },
            None,
        ),
        (
            "contract_obligation_extraction",
            {
                "task_key": "contract_obligation_extraction",
                "findings": [
                    {
                        "kind": "reporting_obligation",
                        "owner_party": "vendor",
                        "due_date": "2026-06-30",
                        "detail": "Deliver annual SOC 2 Type II report.",
                        "evidence": "Vendor shall provide SOC 2 report by 2026-06-30.",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": cit,
                "confidence": 0.89,
            },
            None,
        ),
        (
            "contract_summary",
            {
                "task_key": "contract_summary",
                "summary": "Standard 12-month MSA with Net 30 payment terms.",
                "findings": [
                    {
                        "kind": "commercial_term",
                        "topic": "Payment Terms",
                        "detail": "Net 30 days from invoice receipt.",
                        "evidence": "Invoices are payable within thirty (30) days.",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": cit,
                "confidence": 0.92,
            },
            None,
        ),
        (
            "contract_risk_summary",
            {
                "task_key": "contract_risk_summary",
                "summary": "High liability risk identified.",
                "findings": [
                    {
                        "kind": "liability_risk",
                        "severity": "high",
                        "detail": "Unlimited liability exposure.",
                        "evidence": "Vendor liability shall be unlimited.",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": cit,
                "confidence": 0.9,
            },
            None,
        ),
    ]

    for key, payload, baselines in valid_cases:
        ok, out = validate_model_output(
            TASK_REGISTRY[key], _resp(payload), {doc_id}, baseline_refs=baselines
        )
        assert ok is True, f"{key} failed: {out}"

    # Extra unknown field rejected (extra="forbid")
    extra_payload = json.loads(json.dumps(valid_cases[2][1]))
    extra_payload["findings"][0]["unexpected_field"] = "nope"
    ok, _ = validate_model_output(
        TASK_REGISTRY["contract_metadata_extraction"], _resp(extra_payload), {doc_id}
    )
    assert ok is False

    # Missing citation when source documents are present is rejected by task-level policy
    no_cit = json.loads(json.dumps(valid_cases[2][1]))
    no_cit["citations"] = []
    ok, _ = validate_model_output(
        TASK_REGISTRY["contract_metadata_extraction"], _resp(no_cit), {doc_id}
    )
    assert ok is False

    # Valid baseline_body_sha256 matching supplied baseline_refs passes
    valid_sha = "a" * 64
    baseline_refs_with_sha = [{**baseline_refs[0], "body_sha256": valid_sha}]
    with_sha = json.loads(json.dumps(valid_cases[1][1]))
    with_sha["findings"][0]["baseline_body_sha256"] = valid_sha
    ok, _ = validate_model_output(
        TASK_REGISTRY["contract_comparison"],
        _resp(with_sha),
        {doc_id},
        baseline_refs=baseline_refs_with_sha,
    )
    assert ok is True

    # Comparison finding referencing contract doc_id, unsupplied ID, wrong version_no,
    # wrong body_sha256, or wrong baseline_kind is rejected
    for mutator in (
        lambda f: f.__setitem__("baseline_id", doc_id),
        lambda f: f.__setitem__("baseline_id", str(uuid.uuid4())),
        lambda f: f.__setitem__("baseline_version_no", 99),
        lambda f: f.__setitem__("baseline_body_sha256", "b" * 64),
        lambda f: f.__setitem__("baseline_kind", "clause_library"),
    ):
        bad_baseline = json.loads(json.dumps(with_sha))
        mutator(bad_baseline["findings"][0])
        ok, _ = validate_model_output(
            TASK_REGISTRY["contract_comparison"],
            _resp(bad_baseline),
            {doc_id},
            baseline_refs=baseline_refs_with_sha,
        )
        assert ok is False


def test_apply_contract_ai_result_guards_and_accepted_semantics() -> None:
    tenant_id = uuid.uuid4()
    contract_id = uuid.uuid4()
    version_id = uuid.uuid4()
    doc_id = uuid.uuid4()

    contract = Contract(
        id=contract_id,
        tenant_id=tenant_id,
        vendor_id=uuid.uuid4(),
        title="Supply MSA",
        contract_type="msa",
        status="draft",
        owner_id=uuid.uuid4(),
        current_version_id=version_id,
        current_version_no=1,
        created_by=uuid.uuid4(),
    )
    version = ContractVersion(
        id=version_id,
        tenant_id=tenant_id,
        contract_id=contract_id,
        version_no=1,
        body_text="Confidentiality terms...",
        document_id=doc_id,
        document_status="released",
        frozen=False,
        created_by=uuid.uuid4(),
    )
    valid_payload = {
        "clause_type": "confidentiality",
        "title": "Mutual NDA Clause",
        "body": "Parties shall maintain confidentiality for 3 years.",
    }

    # Missing contract.edit permission
    no_edit = _actor(permissions=frozenset({"contract.read"}))
    with pytest.raises(Forbidden):
        apply_contract_ai_result(
            _FakeSession(),
            no_edit,
            task_key="contract_clause_identification",
            subject_kind="contract",
            subject_id=contract_id,
            source_document_ids=(doc_id,),
            payload=valid_payload,
        )

    # External user rejected
    ext = _actor(user_kind="external", vendor_id=contract.vendor_id)
    with pytest.raises(Forbidden):
        apply_contract_ai_result(
            _FakeSession(),
            ext,
            task_key="contract_clause_identification",
            subject_kind="contract",
            subject_id=contract_id,
            source_document_ids=(doc_id,),
            payload=valid_payload,
        )

    # Advisory tasks rejected
    internal = _actor()
    for advisory_task in (
        "contract_comparison",
        "contract_metadata_extraction",
        "contract_obligation_extraction",
        "contract_summary",
        "contract_risk_summary",
    ):
        with pytest.raises(Forbidden):
            apply_contract_ai_result(
                _FakeSession(),
                internal,
                task_key=advisory_task,
                subject_kind="contract",
                subject_id=contract_id,
                source_document_ids=(doc_id,),
                payload=valid_payload,
            )

    # Non-editable contract status rejected
    contract.status = "approved"
    sess = _FakeSession(
        {(Contract, contract_id): contract, (ContractVersion, version_id): version}
    )
    with pytest.raises(Conflict):
        apply_contract_ai_result(
            sess,
            internal,
            task_key="contract_clause_identification",
            subject_kind="contract",
            subject_id=contract_id,
            source_document_ids=(doc_id,),
            payload=valid_payload,
        )
    contract.status = "draft"

    # Frozen version rejected
    version.frozen = True
    with pytest.raises(Conflict):
        apply_contract_ai_result(
            sess,
            internal,
            task_key="contract_clause_identification",
            subject_kind="contract",
            subject_id=contract_id,
            source_document_ids=(doc_id,),
            payload=valid_payload,
        )
    version.frozen = False

    # Cross-contract / wrong-version source_document_id rejected
    with pytest.raises(Conflict):
        apply_contract_ai_result(
            sess,
            internal,
            task_key="contract_clause_identification",
            subject_kind="contract",
            subject_id=contract_id,
            source_document_ids=(uuid.uuid4(),),
            payload=valid_payload,
        )

    # Missing explicit clause fields rejected (no fallback)
    with pytest.raises(ValidationFailed):
        apply_contract_ai_result(
            sess,
            internal,
            task_key="contract_clause_identification",
            subject_kind="contract",
            subject_id=contract_id,
            source_document_ids=(doc_id,),
            payload={"clause_type": "confidentiality", "detail": "d", "evidence": "e"},
        )

    # Valid apply creates ContractClause with established accepted semantics & preserves status
    with patch("trust.modules.contracts.ai_adapter.record_tenant_event") as mock_audit:
        applied = apply_contract_ai_result(
            sess,
            internal,
            task_key="contract_clause_identification",
            subject_kind="contract",
            subject_id=contract_id,
            source_document_ids=(doc_id,),
            payload=valid_payload,
        )
    assert applied is True
    assert contract.status == "draft"
    clauses = [o for o in sess.added if isinstance(o, ContractClause)]
    assert len(clauses) == 1
    assert clauses[0].source == "ai_suggestion_accepted"
    assert clauses[0].status == "accepted"
    assert clauses[0].clause_type == "confidentiality"
    assert clauses[0].title == "Mutual NDA Clause"
    assert clauses[0].body == "Parties shall maintain confidentiality for 3 years."
    mock_audit.assert_called_once()


def test_gateway_review_result_finding_selection_and_edited_payload() -> None:
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    contract_id = uuid.uuid4()
    job_id = uuid.uuid4()
    result_id = uuid.uuid4()

    principal = Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"ai.result.review", "contract.edit"}),
        is_platform_admin=False,
        correlation_id="corr-1",
    )

    finding_0 = {
        "kind": "identified_clause",
        "clause_type": "confidentiality",
        "title": "NDA 0",
        "body": "Keep secrets 0.",
        "detail": "Found clause 0.",
        "evidence": "Keep secrets 0.",
    }
    finding_1 = {
        "kind": "identified_clause",
        "clause_type": "indemnity",
        "title": "Indemnity 1",
        "body": "Indemnify losses 1.",
        "detail": "Found clause 1.",
        "evidence": "Indemnify losses 1.",
    }

    class _CaptureApply(ApplyResultPort):
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def apply(
            self,
            session: Any,
            actor: ActorSnapshot,
            *,
            task_key: str,
            subject_kind: str,
            subject_id: uuid.UUID,
            source_document_ids: tuple[uuid.UUID, ...],
            payload: dict[str, Any],
        ) -> bool:
            self.calls.append({"task_key": task_key, "payload": payload})
            return True

    def _run_review(
        findings: list[dict[str, Any]],
        *,
        decision: str = "accepted",
        finding_index: int | None = None,
        edited_output: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
        job = AiJob(
            id=job_id,
            tenant_id=tenant_id,
            task_key="contract_clause_identification",
            subject_module="contracts",
            subject_kind="contract",
            subject_id=contract_id,
            source_document_ids=[],
            idempotency_key="k1",
            request_fingerprint="fp1",
            requested_by=user_id,
            status="needs_review",
        )
        res = AiResult(
            id=result_id,
            tenant_id=tenant_id,
            job_id=job_id,
            output_json={
                "task_key": "contract_clause_identification",
                "findings": findings,
                "citations": [],
                "confidence": 0.9,
            },
            confidence=Decimal("0.9000"),
            validation_status="valid",
            human_review_status="pending",
            apply_status="not_applicable",
            provenance_json={},
        )

        class _ReviewSession(_FakeSession):
            def execute(self, stmt: Any) -> Any:
                m = MagicMock()
                m.scalar_one_or_none.return_value = res
                return m

        sess = _ReviewSession({(AiJob, job_id): job, (AiResult, result_id): res})
        apply_port = _CaptureApply()
        gw = AIGateway(apply_port=apply_port)
        ctx = MagicMock(spec=PlatformContext)
        ctx.engine = MagicMock()

        @contextmanager
        def _fake_ts(*args: Any, **kwargs: Any):
            yield sess

        audit_meta: dict[str, Any] = {}

        def _capture_audit(*args: Any, **kwargs: Any) -> None:
            audit_meta.update(kwargs.get("metadata") or {})

        with (
            patch("trust.modules.trust_ai.gateway.tenant_session", _fake_ts),
            patch("trust.modules.trust_ai.gateway.record_tenant_event", _capture_audit),
        ):
            out = gw.review_result(
                ctx,
                principal,
                result_id,
                decision=decision,
                edited_output=edited_output,
                apply_to_record=True,
                finding_index=finding_index,
            )
        return out, apply_port.calls, audit_meta

    # 1 finding + omitted finding_index succeeds
    out, calls, meta = _run_review([finding_0])
    assert out["apply_status"] == "applied"
    assert out["selected_finding_index"] == 0
    assert calls[0]["payload"] == {
        "clause_type": "confidentiality",
        "title": "NDA 0",
        "body": "Keep secrets 0.",
    }
    assert meta["selected_finding_index"] == 0

    # Multiple findings + omitted finding_index fails
    with pytest.raises(ValidationFailed, match="finding_index is required"):
        _run_review([finding_0, finding_1], finding_index=None)

    # Multiple findings + out-of-range finding_index fails
    with pytest.raises(ValidationFailed, match="out of range"):
        _run_review([finding_0, finding_1], finding_index=2)

    # Multiple findings + valid finding_index=1 selects exact finding_1
    out, calls, meta = _run_review([finding_0, finding_1], finding_index=1)
    assert out["selected_finding_index"] == 1
    assert calls[0]["payload"] == {
        "clause_type": "indemnity",
        "title": "Indemnity 1",
        "body": "Indemnify losses 1.",
    }
    assert meta["selected_finding_index"] == 1

    # Edited decision requires explicit clause_type, title, body
    with pytest.raises(
        ValidationFailed, match="requires non-empty clause_type, title, and body"
    ):
        _run_review(
            [finding_0], decision="edited", edited_output={"clause_type": "nda"}
        )

    out, calls, _ = _run_review(
        [finding_0],
        decision="edited",
        edited_output={
            "clause_type": "nda",
            "title": "Edited NDA",
            "body": "Edited body.",
        },
    )
    assert out["apply_status"] == "applied"
    assert calls[0]["payload"] == {
        "clause_type": "nda",
        "title": "Edited NDA",
        "body": "Edited body.",
    }


def test_doc_access_cross_contract_not_released_and_external_visibility() -> None:
    tenant_id = uuid.uuid4()
    contract_id = uuid.uuid4()
    other_contract_id = uuid.uuid4()
    version_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    vendor_id = uuid.uuid4()

    contract = Contract(
        id=contract_id,
        tenant_id=tenant_id,
        vendor_id=vendor_id,
        title="Draft MSA",
        contract_type="msa",
        status="draft",
        owner_id=uuid.uuid4(),
        current_version_id=version_id,
        current_version_no=1,
        created_by=uuid.uuid4(),
    )
    version = ContractVersion(
        id=version_id,
        tenant_id=tenant_id,
        contract_id=contract_id,
        version_no=1,
        body_text="Body",
        document_id=doc_id,
        document_status="quarantined",
        document_sha256="deadbeef",
        created_by=uuid.uuid4(),
    )

    class _DocSession(_FakeSession):
        def execute(self, stmt: Any) -> Any:
            m = MagicMock()
            m.scalar_one_or_none.return_value = version
            return m

    sess = _DocSession({(Contract, contract_id): contract})

    @contextmanager
    def _fake_ts(*args: Any, **kwargs: Any):
        yield sess

    with patch("trust.modules.contracts.doc_access.tenant_session", _fake_ts):
        # Cross-contract rejected
        with pytest.raises(Forbidden):
            authorize_and_get_contract_document(
                MagicMock(), _actor(), doc_id, expected_subject_id=other_contract_id
            )

        # External user cannot read internal draft contract even for same vendor
        with pytest.raises(Forbidden):
            authorize_and_get_contract_document(
                MagicMock(),
                _actor(user_kind="external", vendor_id=vendor_id),
                doc_id,
                expected_subject_id=contract_id,
            )

        # Unreleased document raises DocumentNotReleased (DOCUMENT_NOT_RELEASED)
        with pytest.raises(DocumentNotReleased) as exc_info:
            authorize_and_get_contract_document(
                MagicMock(), _actor(), doc_id, expected_subject_id=contract_id
            )
        assert exc_info.value.code == "DOCUMENT_NOT_RELEASED"

        # Released document binds subject_id to contract.id
        version.document_status = "released"
        ref = authorize_and_get_contract_document(
            MagicMock(), _actor(), doc_id, expected_subject_id=contract_id
        )
        assert ref.subject_id == contract_id


def test_deterministic_contract_analyzer_regression() -> None:
    analyzer = RuleBasedContractAnalyzer()
    res = analyzer.analyze(
        "Confidentiality and Payment terms Net 30 with Unlimited Liability.",
        "msa",
        date(2026, 1, 1),
        date(2027, 1, 1),
        Decimal(10000),
    )
    kinds = {r.kind for r in res}
    assert "clause_identified" in kinds
    assert "risky_term" in kinds
