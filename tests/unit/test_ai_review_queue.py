"""Unit tests for Step 18.7 unified AI review queue, result detail, and apply capability."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.modules.trust_ai.gateway import (
    SUPPORTED_REVIEW_MODULES,
    AIGateway,
    _safe_provenance,
)
from trust.modules.trust_ai.models import AiJob, AiResult
from trust.modules.trust_ai.tasks import TASK_REGISTRY, is_apply_supported
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed


def _principal(
    *,
    user_kind: str = "internal",
    permissions: frozenset[str] = frozenset({"ai.result.review"}),
) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind=user_kind,
        vendor_id=uuid.uuid4() if user_kind == "external" else None,
        permissions=permissions,
        is_platform_admin=False,
        correlation_id="rq-unit",
    )


def test_apply_supported_single_source_of_truth() -> None:
    apply_tasks = {k for k, v in TASK_REGISTRY.items() if v.apply_supported}
    assert apply_tasks == {
        "vendor_document_extraction",
        "contract_clause_identification",
    }
    for key in TASK_REGISTRY:
        assert is_apply_supported(key) is (key in apply_tasks)
    assert is_apply_supported("unknown_task") is False
    assert frozenset({"vendors", "contracts", "forms"}) == SUPPORTED_REVIEW_MODULES


def test_safe_provenance_strips_sensitive_or_unknown_keys() -> None:
    prov = {
        "provider_id": "mock",
        "model_id": "m1",
        "storage_key": "tenants/secret/path",
        "raw_text": "unredacted secret document",
        "api_key": "sk-secret",
        "baseline_refs": [{"kind": "template", "id": "1"}],
    }
    safe = _safe_provenance(prov)
    assert safe == {
        "provider_id": "mock",
        "model_id": "m1",
        "baseline_refs": [{"kind": "template", "id": "1"}],
    }
    assert "storage_key" not in safe
    assert "raw_text" not in safe
    assert "api_key" not in safe


def test_review_queue_and_detail_authorization_and_validation() -> None:
    gw = AIGateway()
    ctx = MagicMock(spec=PlatformContext)
    ctx.engine = MagicMock()

    # External user denied on queue and detail
    ext = _principal(user_kind="external")
    with pytest.raises(Forbidden):
        gw.get_review_queue(ctx, ext)
    with pytest.raises(Forbidden):
        gw.get_result_detail(ctx, ext, uuid.uuid4())

    # Missing ai.result.review denied
    no_perm = _principal(permissions=frozenset({"ai.job.read"}))
    with pytest.raises(Forbidden):
        gw.get_review_queue(ctx, no_perm)
    with pytest.raises(Forbidden):
        gw.get_result_detail(ctx, no_perm, uuid.uuid4())

    # Unsupported subject_module (e.g., privacy_compliance, vault) and invalid params rejected
    reviewer = _principal()
    for bad_mod in ("privacy_compliance", "vault", "unknown"):
        with pytest.raises(ValidationFailed):
            gw.get_review_queue(ctx, reviewer, subject_module=bad_mod)
    with pytest.raises(ValidationFailed):
        gw.get_review_queue(ctx, reviewer, human_review_status="not_required")
    with pytest.raises(ValidationFailed):
        gw.get_review_queue(ctx, reviewer, limit=0)
    with pytest.raises(ValidationFailed):
        gw.get_review_queue(ctx, reviewer, offset=-1)


def test_result_detail_live_staleness_checks_for_forms_vendors_and_contracts() -> None:
    tenant_id = uuid.uuid4()
    job_id = uuid.uuid4()
    res_id = uuid.uuid4()
    subject_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    now = datetime.now(UTC)

    class _FakeSess:
        def __init__(self, job: AiJob, res: AiResult) -> None:
            self._job = job
            self._res = res

        def get(self, model: type[Any], obj_id: uuid.UUID) -> Any:
            if model is AiResult and obj_id == res_id:
                return self._res
            if model is AiJob and obj_id == job_id:
                return self._job
            return None

        def execute(self, stmt: Any) -> Any:
            m = MagicMock()
            m.scalars.return_value.all.return_value = []
            return m

    def _run_detail(
        *,
        subject_module: str,
        task_key: str,
        prov: dict[str, Any],
        subject_access: Any = None,
        doc_access: Any = None,
    ) -> dict[str, Any]:
        job = AiJob(
            id=job_id,
            tenant_id=tenant_id,
            task_key=task_key,
            subject_module=subject_module,
            subject_kind="vendor" if subject_module == "vendors" else "form_submission",
            subject_id=subject_id,
            source_document_ids=[str(doc_id)],
            idempotency_key="k",
            request_fingerprint="fp",
            requested_by=uuid.uuid4(),
            routing_policy="private_only",
            status="needs_review",
        )
        res = AiResult(
            id=res_id,
            tenant_id=tenant_id,
            job_id=job_id,
            output_json={
                "task_key": task_key,
                "findings": [],
                "citations": [],
                "confidence": 0.9,
            },
            confidence=Decimal("0.9000"),
            validation_status="valid",
            human_review_status="pending",
            apply_status="not_applicable",
            provenance_json=prov,
            created_at=now,
        )
        sess = _FakeSess(job, res)

        @contextmanager
        def _fake_ts(*args: Any, **kwargs: Any):
            yield sess

        gw = AIGateway(subject_access=subject_access, doc_access=doc_access)
        ctx = MagicMock(spec=PlatformContext)
        ctx.engine = MagicMock()
        with patch("trust.modules.trust_ai.gateway.tenant_session", _fake_ts):
            return gw.get_result_detail(ctx, _principal(), res_id)

    # Privacy compliance result is hidden as NotFound
    with pytest.raises(NotFound):
        _run_detail(
            subject_module="privacy_compliance",
            task_key="evidence_classification",
            prov={},
        )

    # Vendor result with absent state hash still checks doc_access and marks stale if doc quarantined
    subj_ok = MagicMock()
    subj_ok.authorize_subject.return_value = {}
    doc_quarantined = MagicMock()
    doc_quarantined.authorize_and_get_released.side_effect = Conflict("not released")
    d_vendor = _run_detail(
        subject_module="vendors",
        task_key="vendor_document_extraction",
        prov={"provider_id": "mock"},
        subject_access=subj_ok,
        doc_access=doc_quarantined,
    )
    assert d_vendor["is_stale"] is True
    assert d_vendor["apply_supported"] is True

    # Forms result with mismatched subject_state_hash is marked stale
    subj_stale = MagicMock()
    subj_stale.authorize_subject.return_value = {"subject_state_hash": "new-hash"}
    d_forms = _run_detail(
        subject_module="forms",
        task_key="form_response_analysis",
        prov={"subject_state_hash": "old-hash"},
        subject_access=subj_stale,
    )
    assert d_forms["is_stale"] is True
    assert d_forms["apply_supported"] is False
