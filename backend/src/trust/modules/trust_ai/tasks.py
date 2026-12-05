"""Task catalogue and schema definitions for Trust AI (no generic chatbot)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _StrictFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VendorDocumentExtractionFinding(_StrictFinding):
    kind: Literal["tax_id", "expiry_date", "legal_name", "doc_type", "needs_manual_review"]
    requirement_key: str | None = Field(default=None, min_length=1, max_length=60)
    expires_on: str | None = Field(default=None, max_length=20)
    value: str | None = Field(default=None, max_length=500)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)

    @field_validator("expires_on")
    @classmethod
    def _valid_iso_date(cls, v: str | None) -> str | None:
        if v is not None:
            date.fromisoformat(v)
        return v


class MissingDocumentFinding(_StrictFinding):
    kind: Literal["missing_mandatory", "expired_document", "expiring_soon", "rejected_document"]
    requirement_key: str = Field(min_length=1, max_length=60)
    reason: str = Field(min_length=1, max_length=500)
    severity: Literal["info", "warn"] = "warn"
    evidence: str | None = Field(default=None, max_length=1000)


class VendorConsistencyFinding(_StrictFinding):
    kind: Literal[
        "name_mismatch",
        "doc_type_mismatch",
        "expiry_conflict",
        "tax_id_mismatch",
        "consistent",
    ]
    severity: Literal["info", "warn"]
    detail: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


class VendorProfileFinding(_StrictFinding):
    kind: Literal["profile_attribute", "profile_gap", "onboarding_note"]
    field: str = Field(min_length=1, max_length=80)
    detail: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=1000)


class VendorRiskFinding(_StrictFinding):
    kind: Literal[
        "missing_mandatory_documents",
        "expired_documents",
        "documents_expiring_soon",
        "rejected_uploads",
        "profile_gap",
        "document_warning",
    ]
    severity: Literal["info", "warn", "high"]
    detail: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=1000)


class ContractClauseIdentificationFinding(_StrictFinding):
    kind: Literal["identified_clause", "missing_clause", "non_standard_clause"]
    clause_type: str = Field(min_length=1, max_length=60)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=10000)
    detail: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


class ContractComparisonFinding(_StrictFinding):
    kind: Literal["deviation", "missing_baseline_clause", "extra_clause", "aligned"]
    clause_type: str = Field(min_length=1, max_length=60)
    severity: Literal["info", "warn", "high"]
    detail: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000)
    baseline_kind: Literal["template", "clause_library"] | None = None
    baseline_id: uuid.UUID | None = None
    baseline_version_no: int | None = Field(default=None, ge=1)
    baseline_body_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


class ContractRiskFinding(_StrictFinding):
    kind: Literal[
        "liability_risk",
        "indemnity_risk",
        "termination_risk",
        "ip_risk",
        "confidentiality_risk",
        "compliance_risk",
        "commercial_risk",
    ]
    severity: Literal["info", "warn", "high"]
    detail: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


class ContractObligationFinding(_StrictFinding):
    kind: Literal[
        "delivery_obligation",
        "payment_obligation",
        "reporting_obligation",
        "renewal_notice",
        "security_obligation",
        "audit_right",
    ]
    owner_party: Literal["organization", "vendor", "mutual"]
    due_date: str | None = Field(default=None, max_length=20)
    detail: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)

    @field_validator("due_date")
    @classmethod
    def _valid_iso_due_date(cls, v: str | None) -> str | None:
        if v is not None:
            date.fromisoformat(v)
        return v


class ContractSummaryFinding(_StrictFinding):
    kind: Literal["key_term", "commercial_term", "governance_term", "open_question"]
    topic: str = Field(min_length=1, max_length=100)
    detail: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


class ContractMetadataExtractionFinding(_StrictFinding):
    kind: Literal[
        "effective_date",
        "expiry_date",
        "renewal_date",
        "notice_days",
        "value_amount",
        "value_currency",
        "party_name",
        "governing_law",
        "needs_manual_review",
    ]
    field: str = Field(min_length=1, max_length=60)
    value: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


class FormResponseAnalysisFinding(_StrictFinding):
    kind: Literal[
        "missing_information", "inconsistent_answer", "schema_mismatch", "completeness_note"
    ]
    field_key: str | None = Field(default=None, min_length=1, max_length=80)
    severity: Literal["info", "warn", "high"]
    detail: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


class FormValidationAssistanceFinding(_StrictFinding):
    kind: Literal[
        "missing_required", "format_issue", "conditional_field_gap", "attachment_mismatch"
    ]
    field_key: str = Field(min_length=1, max_length=80)
    severity: Literal["info", "warn"]
    detail: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


class FormSubmissionSummaryFinding(_StrictFinding):
    kind: Literal["key_disclosure", "risk_flag", "supporting_evidence", "open_question"]
    field_key: str | None = Field(default=None, min_length=1, max_length=80)
    detail: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


class FormEvidenceConsistencyFinding(_StrictFinding):
    kind: Literal[
        "answer_document_match",
        "answer_document_mismatch",
        "missing_supporting_document",
        "unverified_claim",
    ]
    field_key: str = Field(min_length=1, max_length=80)
    severity: Literal["info", "warn", "high"]
    detail: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000)
    source_document_id: uuid.UUID | None = None
    page_no: int | None = Field(default=None, ge=1, le=500)


TASK_FINDING_MODELS: dict[str, type[BaseModel]] = {
    "vendor_document_extraction": VendorDocumentExtractionFinding,
    "missing_document_detection": MissingDocumentFinding,
    "vendor_document_consistency": VendorConsistencyFinding,
    "vendor_profile_summary": VendorProfileFinding,
    "vendor_risk_summary": VendorRiskFinding,
    "contract_clause_identification": ContractClauseIdentificationFinding,
    "contract_comparison": ContractComparisonFinding,
    "contract_metadata_extraction": ContractMetadataExtractionFinding,
    "contract_obligation_extraction": ContractObligationFinding,
    "contract_summary": ContractSummaryFinding,
    "contract_risk_summary": ContractRiskFinding,
    "form_response_analysis": FormResponseAnalysisFinding,
    "form_validation_assistance": FormValidationAssistanceFinding,
    "form_submission_summary": FormSubmissionSummaryFinding,
    "form_evidence_consistency": FormEvidenceConsistencyFinding,
}


@dataclass(frozen=True)
class TaskDefinition:
    task_key: str
    subject_module: str
    subject_kind: str
    allow_cloud: bool
    external_allowed: bool
    requires_human_review: bool
    estimated_tokens: int
    required_output_keys: tuple[str, ...]
    requires_document_citations: bool = False
    requires_source_documents: bool = False
    apply_supported: bool = False


TASK_REGISTRY: dict[str, TaskDefinition] = {
    "vendor_document_extraction": TaskDefinition(
        task_key="vendor_document_extraction",
        subject_module="vendors",
        subject_kind="vendor",
        allow_cloud=False,
        external_allowed=True,
        requires_human_review=True,
        estimated_tokens=2_000,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
        requires_document_citations=True,
        apply_supported=True,
    ),
    "missing_document_detection": TaskDefinition(
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_kind="vendor",
        allow_cloud=True,
        external_allowed=True,
        requires_human_review=True,
        estimated_tokens=1_500,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
    ),
    "vendor_risk_summary": TaskDefinition(
        task_key="vendor_risk_summary",
        subject_module="vendors",
        subject_kind="vendor",
        allow_cloud=False,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=2_500,
        required_output_keys=("task_key", "summary", "findings", "citations", "confidence"),
    ),
    "vendor_document_consistency": TaskDefinition(
        task_key="vendor_document_consistency",
        subject_module="vendors",
        subject_kind="vendor",
        allow_cloud=False,
        external_allowed=True,
        requires_human_review=True,
        estimated_tokens=2_000,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
        requires_document_citations=True,
    ),
    "vendor_profile_summary": TaskDefinition(
        task_key="vendor_profile_summary",
        subject_module="vendors",
        subject_kind="vendor",
        allow_cloud=False,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=2_000,
        required_output_keys=("task_key", "summary", "findings", "citations", "confidence"),
    ),
    "contract_clause_identification": TaskDefinition(
        task_key="contract_clause_identification",
        subject_module="contracts",
        subject_kind="contract",
        allow_cloud=True,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=3_000,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
        requires_document_citations=True,
        apply_supported=True,
    ),
    "contract_comparison": TaskDefinition(
        task_key="contract_comparison",
        subject_module="contracts",
        subject_kind="contract",
        allow_cloud=True,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=3_500,
        required_output_keys=("task_key", "summary", "findings", "citations", "confidence"),
        requires_document_citations=True,
    ),
    "contract_risk_summary": TaskDefinition(
        task_key="contract_risk_summary",
        subject_module="contracts",
        subject_kind="contract",
        allow_cloud=True,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=3_000,
        required_output_keys=("task_key", "summary", "findings", "citations", "confidence"),
        requires_document_citations=True,
    ),
    "contract_obligation_extraction": TaskDefinition(
        task_key="contract_obligation_extraction",
        subject_module="contracts",
        subject_kind="contract",
        allow_cloud=True,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=3_000,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
        requires_document_citations=True,
    ),
    "contract_summary": TaskDefinition(
        task_key="contract_summary",
        subject_module="contracts",
        subject_kind="contract",
        allow_cloud=True,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=2_500,
        required_output_keys=("task_key", "summary", "findings", "citations", "confidence"),
        requires_document_citations=True,
    ),
    "contract_metadata_extraction": TaskDefinition(
        task_key="contract_metadata_extraction",
        subject_module="contracts",
        subject_kind="contract",
        allow_cloud=True,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=2_500,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
        requires_document_citations=True,
    ),
    "form_response_analysis": TaskDefinition(
        task_key="form_response_analysis",
        subject_module="forms",
        subject_kind="form_submission",
        allow_cloud=False,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=2_000,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
        requires_document_citations=True,
    ),
    "form_validation_assistance": TaskDefinition(
        task_key="form_validation_assistance",
        subject_module="forms",
        subject_kind="form_submission",
        allow_cloud=False,
        external_allowed=True,
        requires_human_review=False,
        estimated_tokens=1_500,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
        requires_document_citations=True,
    ),
    "form_submission_summary": TaskDefinition(
        task_key="form_submission_summary",
        subject_module="forms",
        subject_kind="form_submission",
        allow_cloud=False,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=2_000,
        required_output_keys=("task_key", "summary", "findings", "citations", "confidence"),
        requires_document_citations=True,
    ),
    "form_evidence_consistency": TaskDefinition(
        task_key="form_evidence_consistency",
        subject_module="forms",
        subject_kind="form_submission",
        allow_cloud=False,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=2_500,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
        requires_document_citations=True,
        requires_source_documents=True,
    ),
    "evidence_classification": TaskDefinition(
        task_key="evidence_classification",
        subject_module="privacy_compliance",
        subject_kind="compliance_evidence",
        allow_cloud=True,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=2_000,
        required_output_keys=("task_key", "findings", "citations", "confidence"),
    ),
    "policy_recommendation": TaskDefinition(
        task_key="policy_recommendation",
        subject_module="privacy_compliance",
        subject_kind="compliance_policy",
        allow_cloud=True,
        external_allowed=False,
        requires_human_review=True,
        estimated_tokens=2_500,
        required_output_keys=("task_key", "summary", "findings", "citations", "confidence"),
    ),
}


def get_task_definition(task_key: str) -> TaskDefinition | None:
    return TASK_REGISTRY.get(task_key)


def is_apply_supported(task_key: str) -> bool:
    task = get_task_definition(task_key)
    return bool(task and task.apply_supported)
