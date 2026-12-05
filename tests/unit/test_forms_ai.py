"""Unit tests for Step 18.6 Forms AI tasks, schemas, authorization, minimization, and guards."""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from trust.modules.forms.ai_adapter import (
    apply_form_ai_result,
    authorize_and_summarize_submission,
    compute_submission_state_hash,
)
from trust.modules.forms.doc_access import (
    DocumentNotReleased,
    authorize_and_get_form_attachment,
)
from trust.modules.forms.models import Form, FormAttachment, FormSubmission, FormVersion
from trust.modules.trust_ai.gateway import (
    AIGateway,
    _authorize_submission,
    validate_model_output,
)
from trust.modules.trust_ai.models import AiJob, AiResult
from trust.modules.trust_ai.providers import ModelResponse
from trust.modules.trust_ai.tasks import TASK_FINDING_MODELS, TASK_REGISTRY
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.ai_ports import ActorSnapshot
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed


def _actor(
    *,
    user_id: uuid.UUID | None = None,
    user_kind: str = "internal",
    vendor_id: uuid.UUID | None = None,
    permissions: frozenset[str] = frozenset({"form.read", "form.review"}),
) -> ActorSnapshot:
    return ActorSnapshot(
        user_id=user_id or uuid.uuid4(),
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
        self._exec_scalars: list[Any] = []

    def get(self, model: type[Any], obj_id: uuid.UUID) -> Any:
        return self._objects.get((model, obj_id))

    def execute(self, stmt: Any) -> Any:
        m = MagicMock()
        m.scalars.return_value.all.return_value = self._exec_scalars
        m.scalar_one_or_none.return_value = None
        return m


def test_forms_ai_tasks_registered_with_expected_policies() -> None:
    expected = {
        "form_response_analysis": (
            False,
            False,
            True,
            False,
            ("task_key", "findings", "citations", "confidence"),
        ),
        "form_validation_assistance": (
            False,
            True,
            False,
            False,
            ("task_key", "findings", "citations", "confidence"),
        ),
        "form_submission_summary": (
            False,
            False,
            True,
            False,
            ("task_key", "summary", "findings", "citations", "confidence"),
        ),
        "form_evidence_consistency": (
            False,
            False,
            True,
            True,
            ("task_key", "findings", "citations", "confidence"),
        ),
    }
    forms_tasks = {k for k, v in TASK_REGISTRY.items() if v.subject_module == "forms"}
    assert forms_tasks == set(expected)

    for key, (
        allow_cloud,
        ext_allowed,
        req_review,
        req_docs,
        req_keys,
    ) in expected.items():
        t = TASK_REGISTRY[key]
        assert t.subject_kind == "form_submission"
        assert t.allow_cloud is allow_cloud
        assert t.external_allowed is ext_allowed
        assert t.requires_human_review is req_review
        assert t.requires_document_citations is True
        assert t.requires_source_documents is req_docs
        assert t.required_output_keys == req_keys
        assert key in TASK_FINDING_MODELS


def test_forms_finding_schemas_and_citation_grounding() -> None:
    doc_id = str(uuid.uuid4())
    cit = [{"source_document_id": doc_id, "page_no": 1}]

    valid_cases: list[tuple[str, dict[str, Any]]] = [
        (
            "form_response_analysis",
            {
                "task_key": "form_response_analysis",
                "findings": [
                    {
                        "kind": "inconsistent_answer",
                        "field_key": "retention_days",
                        "severity": "warn",
                        "detail": "Retention days answer conflicts with attached policy.",
                        "evidence": "Retention set to 3650 days vs 365 days.",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": cit,
                "confidence": 0.88,
            },
        ),
        (
            "form_validation_assistance",
            {
                "task_key": "form_validation_assistance",
                "findings": [
                    {
                        "kind": "missing_required",
                        "field_key": "soc2_report",
                        "severity": "warn",
                        "detail": "Required attachment field is empty.",
                        "evidence": "Field soc2_report has no released attachment.",
                    }
                ],
                "citations": [],
                "confidence": 0.95,
            },
        ),
        (
            "form_submission_summary",
            {
                "task_key": "form_submission_summary",
                "summary": "Vendor completed 9 of 10 security questions with SOC 2 attached.",
                "findings": [
                    {
                        "kind": "key_disclosure",
                        "field_key": "encryption_at_rest",
                        "detail": "AES-256 encryption enabled.",
                        "evidence": "Answer: AES-256.",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": cit,
                "confidence": 0.91,
            },
        ),
        (
            "form_evidence_consistency",
            {
                "task_key": "form_evidence_consistency",
                "findings": [
                    {
                        "kind": "answer_document_match",
                        "field_key": "iso_certified",
                        "severity": "info",
                        "detail": "ISO 27001 certificate confirms active certification.",
                        "evidence": "Certificate valid through 2027.",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": cit,
                "confidence": 0.93,
            },
        ),
    ]

    for key, payload in valid_cases:
        allowed = {doc_id} if payload["citations"] else set()
        ok, out = validate_model_output(TASK_REGISTRY[key], _resp(payload), allowed)
        assert ok is True, f"{key} failed: {out}"

    # Extra unknown field rejected
    bad_extra = json.loads(json.dumps(valid_cases[0][1]))
    bad_extra["findings"][0]["extra_key"] = "forbidden"
    ok, _ = validate_model_output(
        TASK_REGISTRY["form_response_analysis"], _resp(bad_extra), {doc_id}
    )
    assert ok is False

    # Missing citation when source document is supplied is rejected
    no_cit = json.loads(json.dumps(valid_cases[3][1]))
    no_cit["citations"] = []
    ok, _ = validate_model_output(
        TASK_REGISTRY["form_evidence_consistency"], _resp(no_cit), {doc_id}
    )
    assert ok is False

    # form_evidence_consistency rejects submission without source documents
    p = Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"ai.job.create", "form.read"}),
        is_platform_admin=False,
        correlation_id="c1",
    )
    with pytest.raises(ValidationFailed, match="requires at least one source document"):
        _authorize_submission(
            p,
            TASK_REGISTRY["form_evidence_consistency"],
            "forms",
            uuid.uuid4(),
            [],
            None,
            None,
        )


def test_forms_subject_authorization_lifecycle_minimization_and_apply_guard() -> None:
    tenant_id = uuid.uuid4()
    form_id = uuid.uuid4()
    ver_id = uuid.uuid4()
    sub_id = uuid.uuid4()
    submitter_id = uuid.uuid4()
    vendor_id = uuid.uuid4()
    other_vendor_id = uuid.uuid4()

    form = Form(
        id=form_id,
        tenant_id=tenant_id,
        key="sec_q",
        title="Security Questionnaire",
        status="published",
        audience="both",
        created_by=uuid.uuid4(),
    )
    ver = FormVersion(
        id=ver_id,
        tenant_id=tenant_id,
        form_id=form_id,
        version_no=1,
        schema={
            "sections": [
                {
                    "title": "General",
                    "fields": [
                        {
                            "key": "contact_email",
                            "label": "Contact Email",
                            "type": "email",
                            "required": True,
                        },
                        {
                            "key": "encryption_at_rest",
                            "label": "Encryption",
                            "type": "boolean",
                            "required": True,
                        },
                        {
                            "key": "soc2_pdf",
                            "label": "SOC 2",
                            "type": "file",
                            "required": True,
                        },
                    ],
                }
            ]
        },
        immutable=True,
        created_by=uuid.uuid4(),
    )
    sub = FormSubmission(
        id=sub_id,
        tenant_id=tenant_id,
        form_id=form_id,
        form_version_id=ver_id,
        submitter_id=submitter_id,
        vendor_id=vendor_id,
        status="draft",
        answers={"contact_email": "alice@vendor.example", "encryption_at_rest": True},
    )
    sess = _FakeSession(
        {
            (FormSubmission, sub_id): sub,
            (Form, form_id): form,
            (FormVersion, ver_id): ver,
        }
    )

    @contextmanager
    def _fake_ts(*args: Any, **kwargs: Any):
        yield sess

    with patch("trust.modules.forms.ai_adapter.tenant_session", _fake_ts):
        # External vendor owner can run form_validation_assistance on own draft & PII is redacted
        ext_owner = _actor(
            user_id=submitter_id,
            user_kind="external",
            vendor_id=vendor_id,
            permissions=frozenset({"form.submit"}),
        )
        ctx_out = authorize_and_summarize_submission(
            MagicMock(), ext_owner, sub_id, task_key="form_validation_assistance"
        )
        assert ctx_out["missing_required_fields"] == ["soc2_pdf"]
        assert ctx_out["answers"]["contact_email"] == {
            "provided": True,
            "redacted": True,
        }
        assert "alice@vendor.example" not in json.dumps(ctx_out)
        assert "subject_state_hash" in ctx_out

        # External vendor cannot access reviewer-facing tasks
        with pytest.raises(Forbidden):
            authorize_and_summarize_submission(
                MagicMock(), ext_owner, sub_id, task_key="form_response_analysis"
            )

        # Other vendor denied
        other_ext = _actor(
            user_id=submitter_id,
            user_kind="external",
            vendor_id=other_vendor_id,
            permissions=frozenset({"form.submit"}),
        )
        with pytest.raises(Forbidden):
            authorize_and_summarize_submission(
                MagicMock(), other_ext, sub_id, task_key="form_validation_assistance"
            )

        # Submitter with only form.submit cannot access reviewer tasks even when submitted
        sub.status = "submitted"
        internal_submitter = _actor(
            user_id=submitter_id,
            permissions=frozenset({"form.submit"}),
        )
        with pytest.raises(Forbidden):
            authorize_and_summarize_submission(
                MagicMock(),
                internal_submitter,
                sub_id,
                task_key="form_response_analysis",
            )

        # Reviewer cannot run form_validation_assistance on submitted submission
        with pytest.raises(Conflict):
            authorize_and_summarize_submission(
                MagicMock(),
                internal_submitter,
                sub_id,
                task_key="form_validation_assistance",
            )

        # Internal reviewer can run reviewer tasks on submitted submission
        reviewer = _actor(permissions=frozenset({"form.read", "form.review"}))
        rev_ctx = authorize_and_summarize_submission(
            MagicMock(), reviewer, sub_id, task_key="form_response_analysis"
        )
        assert rev_ctx["submission_status"] == "submitted"

        # Accepted/rejected submissions are out of scope
        for terminal in ("accepted", "rejected"):
            sub.status = terminal
            with pytest.raises(Conflict):
                authorize_and_summarize_submission(
                    MagicMock(), reviewer, sub_id, task_key="form_response_analysis"
                )

        # Cross-tenant / missing submission returns NotFound
        with pytest.raises(NotFound):
            authorize_and_summarize_submission(
                MagicMock(), reviewer, uuid.uuid4(), task_key="form_response_analysis"
            )

    # apply_form_ai_result unconditionally rejects
    with pytest.raises(Forbidden, match="advisory-only"):
        apply_form_ai_result(
            None,
            _actor(),
            task_key="form_response_analysis",
            subject_kind="form_submission",
            subject_id=sub_id,
            source_document_ids=(),
            payload={},
        )


def test_forms_doc_access_and_stale_result_detection() -> None:
    tenant_id = uuid.uuid4()
    sub_id = uuid.uuid4()
    other_sub_id = uuid.uuid4()
    att_id = uuid.uuid4()
    submitter_id = uuid.uuid4()
    vendor_id = uuid.uuid4()

    sub = FormSubmission(
        id=sub_id,
        tenant_id=tenant_id,
        form_id=uuid.uuid4(),
        form_version_id=uuid.uuid4(),
        submitter_id=submitter_id,
        vendor_id=vendor_id,
        status="draft",
        answers={"q1": "old"},
    )
    att = FormAttachment(
        id=att_id,
        tenant_id=tenant_id,
        submission_id=sub_id,
        field_key="doc",
        storage_key="tenants/t/secret-path",
        filename="evidence.pdf",
        content_type="application/pdf",
        size_bytes=100,
        sha256="deadbeef",
        status="quarantined",
        uploaded_by=submitter_id,
    )
    sess = _FakeSession({(FormAttachment, att_id): att, (FormSubmission, sub_id): sub})

    @contextmanager
    def _fake_ts(*args: Any, **kwargs: Any):
        yield sess

    with patch("trust.modules.forms.doc_access.tenant_session", _fake_ts):
        # Cross-submission attachment rejected
        with pytest.raises(Forbidden):
            authorize_and_get_form_attachment(
                MagicMock(), _actor(), att_id, expected_subject_id=other_sub_id
            )

        # Quarantined attachment raises DocumentNotReleased (DOCUMENT_NOT_RELEASED)
        with pytest.raises(DocumentNotReleased) as exc_info:
            authorize_and_get_form_attachment(
                MagicMock(), _actor(), att_id, expected_subject_id=sub_id
            )
        assert exc_info.value.code == "DOCUMENT_NOT_RELEASED"

        # Released attachment binds subject_id to submission_id
        att.status = "released"
        ref = authorize_and_get_form_attachment(
            MagicMock(), _actor(), att_id, expected_subject_id=sub_id
        )
        assert ref.subject_id == sub_id

    # Stale answer state is rejected on review_result
    old_hash = compute_submission_state_hash(
        sub.form_version_id, "submitted", {"q1": "old"}
    )
    new_hash = compute_submission_state_hash(
        sub.form_version_id, "submitted", {"q1": "new"}
    )
    job_id = uuid.uuid4()
    res_id = uuid.uuid4()
    job = AiJob(
        id=job_id,
        tenant_id=tenant_id,
        task_key="form_response_analysis",
        subject_module="forms",
        subject_kind="form_submission",
        subject_id=sub_id,
        source_document_ids=[],
        idempotency_key="f1",
        request_fingerprint="fp1",
        requested_by=submitter_id,
        status="needs_review",
    )
    res = AiResult(
        id=res_id,
        tenant_id=tenant_id,
        job_id=job_id,
        output_json={
            "task_key": "form_response_analysis",
            "findings": [],
            "citations": [],
            "confidence": 0.9,
        },
        confidence=Decimal("0.9000"),
        validation_status="valid",
        human_review_status="pending",
        apply_status="not_applicable",
        provenance_json={"subject_state_hash": old_hash},
    )

    class _ReviewSess(_FakeSession):
        def execute(self, stmt: Any) -> Any:
            m = MagicMock()
            m.scalar_one_or_none.return_value = res
            return m

    rsess = _ReviewSess({(AiJob, job_id): job, (AiResult, res_id): res})
    subject_port = MagicMock()
    subject_port.authorize_subject.return_value = {"subject_state_hash": new_hash}
    gw = AIGateway(subject_access=subject_port)
    ctx = MagicMock(spec=PlatformContext)
    ctx.engine = MagicMock()
    p = Principal(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"ai.result.review", "form.read"}),
        is_platform_admin=False,
        correlation_id="c1",
    )

    @contextmanager
    def _fake_rts(*args: Any, **kwargs: Any):
        yield rsess

    with (
        patch("trust.modules.trust_ai.gateway.tenant_session", _fake_rts),
        pytest.raises(Conflict, match="stale"),
    ):
        gw.review_result(ctx, p, res_id, decision="accepted", apply_to_record=False)
