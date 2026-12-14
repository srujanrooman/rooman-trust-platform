"""Trust AI Gateway: job creation, idempotency isolation, quota reservation, routing & execution."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trust.modules.trust_ai.models import (
    AiJob,
    AiQuotaCounter,
    AiResult,
    AiReview,
    AiUsageLedger,
    PromptTemplate,
)
from trust.modules.trust_ai.prompts import get_active_template, render_prompt
from trust.modules.trust_ai.providers import (
    ApprovedCloudProvider,
    DeterministicRuleProvider,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    OllamaProvider,
    PrivateRuntimeProvider,
)
from trust.modules.trust_ai.routing import (
    RoutingDecision,
    RoutingInput,
    evaluate_routing_policy,
    redact_for_cloud,
)
from trust.modules.trust_ai.tasks import (
    TASK_FINDING_MODELS,
    ContractClauseIdentificationFinding,
    TaskDefinition,
    get_task_definition,
    is_apply_supported,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.models import MembershipRole, RolePermission
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.identity.models import AppUser
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.ai_ports import (
    ActorSnapshot,
    ApplyResultPort,
    DocumentAccessPort,
    DocumentChunkRef,
    DocumentRetrievalPort,
    SubjectAccessPort,
)
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, DomainError, Forbidden, NotFound, ValidationFailed
from trust.shared.outbox import OutboxEvent

_LEASE_SAFETY_MARGIN_SECONDS = 5.0


class QuotaExceededError(DomainError):
    status = 429
    code = "QUOTA_EXCEEDED"
    title = "AI quota exceeded"


def _now() -> datetime:
    return datetime.now(UTC)


def _period_key(dt: datetime | None = None) -> str:
    d = dt or _now()
    return f"{d.year:04d}-{d.month:02d}"


def _to_actor_snapshot(p: Principal) -> ActorSnapshot:
    return ActorSnapshot(
        user_id=p.user_id,
        tenant_id=p.tenant_id,
        kind=p.kind,
        user_kind=p.user_kind,
        vendor_id=p.vendor_id,
        permissions=p.permissions,
    )


def compute_request_fingerprint(
    *,
    task_key: str,
    subject_module: str,
    subject_kind: str,
    subject_id: uuid.UUID,
    source_document_ids: list[uuid.UUID],
    data_classification: str,
    subject_state_hash: str | None = None,
) -> str:
    data: dict[str, Any] = {
        "task_key": task_key,
        "subject_module": subject_module,
        "subject_kind": subject_kind,
        "subject_id": str(subject_id),
        "source_document_ids": sorted(str(d) for d in source_document_ids),
        "data_classification": data_classification,
    }
    if subject_state_hash is not None:
        data["subject_state_hash"] = subject_state_hash
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_model_output(
    task: TaskDefinition,
    resp: ModelResponse,
    allowed_doc_ids: set[str],
    *,
    retrieved_chunks: list[DocumentChunkRef] | None = None,
    baseline_refs: list[dict[str, Any]] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Validate structured JSON output, task_key match, findings, and grounded citations."""
    data = resp.parsed_json
    if not isinstance(data, dict):
        return False, {"error": "output is not a valid JSON object"}
    for key in task.required_output_keys:
        if key not in data:
            return False, {"error": f"missing required output key '{key}'"}
    if data.get("task_key") != task.task_key:
        return False, {
            "error": f"output task_key '{data.get('task_key')}' does not match '{task.task_key}'"
        }
    if "summary" in task.required_output_keys and (
        not isinstance(data.get("summary"), str) or not str(data["summary"]).strip()
    ):
        return False, {"error": "summary must be a non-empty string"}
    findings = data.get("findings")
    if not isinstance(findings, list) or any(not isinstance(f, dict) for f in findings):
        return False, {"error": "findings must be a list of objects"}
    allowed_baselines: dict[tuple[str, str, int], str | None] = {
        (str(b["kind"]), str(b["id"]), int(b["version_no"])): (
            str(b["body_sha256"]) if b.get("body_sha256") is not None else None
        )
        for b in (baseline_refs or [])
        if isinstance(b, dict) and "kind" in b and "id" in b and "version_no" in b
    }
    finding_model = TASK_FINDING_MODELS.get(task.task_key)
    if finding_model is not None:
        for idx, item in enumerate(findings):
            try:
                parsed_item = finding_model.model_validate(item)
            except PydanticValidationError as exc:
                return False, {
                    "error": f"finding[{idx}] schema validation failed: {exc.errors()[0]['msg']}"
                }
            f_doc = getattr(parsed_item, "source_document_id", None)
            if f_doc is not None and str(f_doc) not in allowed_doc_ids:
                return False, {
                    "error": f"finding[{idx}] references ungrounded source_document_id '{f_doc}'"
                }
            if task.task_key == "contract_comparison":
                b_kind = getattr(parsed_item, "baseline_kind", None)
                b_id = getattr(parsed_item, "baseline_id", None)
                b_ver = getattr(parsed_item, "baseline_version_no", None)
                b_sha = getattr(parsed_item, "baseline_body_sha256", None)
                if b_kind is not None or b_id is not None or b_ver is not None or b_sha is not None:
                    if b_kind is None or b_id is None or b_ver is None:
                        return False, {"error": f"finding[{idx}] has incomplete baseline reference"}
                    b_key = (str(b_kind), str(b_id), int(b_ver))
                    if b_key not in allowed_baselines:
                        return False, {
                            "error": (
                                f"finding[{idx}] references unapproved or unsupplied baseline "
                                f"'{b_kind}:{b_id}:v{b_ver}'"
                            )
                        }
                    if b_sha is not None:
                        expected_sha = allowed_baselines[b_key]
                        if expected_sha is None or b_sha != expected_sha:
                            return False, {
                                "error": (
                                    f"finding[{idx}] baseline_body_sha256 mismatch for "
                                    f"'{b_kind}:{b_id}:v{b_ver}'"
                                )
                            }
    conf = data.get("confidence")
    if (
        isinstance(conf, bool)
        or not isinstance(conf, (int, float))
        or not (0.0 <= float(conf) <= 1.0)
    ):
        return False, {"error": "confidence must be a number between 0 and 1"}
    citations = data.get("citations")
    if not isinstance(citations, list):
        return False, {"error": "citations must be a list"}
    if allowed_doc_ids and task.requires_document_citations and len(citations) == 0:
        return False, {"error": "document-backed task requires at least one grounded citation"}

    chunk_pages = (
        {(str(c.source_document_id), c.page_no) for c in retrieved_chunks}
        if retrieved_chunks
        else None
    )
    chunk_ids = (
        {(str(c.source_document_id), str(c.chunk_id)) for c in retrieved_chunks}
        if retrieved_chunks
        else None
    )
    for cit in citations:
        if not isinstance(cit, dict):
            return False, {"error": "invalid citation entry"}
        doc_id = cit.get("source_document_id")
        if doc_id is None or str(doc_id) not in allowed_doc_ids:
            return False, {"error": f"ungrounded citation source_document_id '{doc_id}'"}
        if chunk_pages is not None:
            page_no = cit.get("page_no")
            if isinstance(page_no, bool) or not isinstance(page_no, int) or page_no < 1:
                return False, {"error": "citation page_no must be a positive integer"}
            if (str(doc_id), page_no) not in chunk_pages:
                return False, {"error": f"ungrounded citation page_no {page_no} for '{doc_id}'"}
            cid = cit.get("chunk_id")
            if (
                cid is not None
                and chunk_ids is not None
                and (str(doc_id), str(cid)) not in chunk_ids
            ):
                return False, {"error": f"ungrounded citation chunk_id '{cid}'"}
    return True, data


def _authorize_submission(
    p: Principal,
    task: TaskDefinition,
    subject_module: str,
    subject_id: uuid.UUID,
    source_document_ids: list[uuid.UUID],
    doc_access: DocumentAccessPort | None,
    subject_access: SubjectAccessPort | None = None,
) -> dict[str, Any]:
    authorize(p, "ai.job.create")
    if subject_module == "vault":
        raise Forbidden("Vault secrets are strictly excluded from AI processing")
    if task.subject_module != subject_module:
        raise ValidationFailed(
            f"task '{task.task_key}' is not allowed for module '{subject_module}'"
        )
    if p.user_kind == "external":
        if not task.external_allowed:
            raise Forbidden("external accounts cannot run this AI task")
        if p.vendor_id is None or (task.subject_kind == "vendor" and subject_id != p.vendor_id):
            raise Forbidden("external account cannot access another vendor's AI subject")
    if task.requires_source_documents and not source_document_ids:
        raise ValidationFailed(f"task '{task.task_key}' requires at least one source document")
    actor = _to_actor_snapshot(p)
    subject_ctx: dict[str, Any] = {}
    if subject_access is not None:
        subject_ctx = subject_access.authorize_subject(
            actor, subject_module, subject_id, task_key=task.task_key
        )
    if doc_access is not None and source_document_ids:
        for doc_id in source_document_ids:
            doc_access.authorize_and_get_released(
                actor, subject_module, doc_id, expected_subject_id=subject_id
            )
    return subject_ctx


def _reserve_quota(
    s: Session,
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    estimated_tokens: int,
) -> AiQuotaCounter:
    pk = _period_key()
    s.execute(
        pg_insert(AiQuotaCounter)
        .values(
            tenant_id=tenant_id,
            period_key=pk,
            jobs_reserved=0,
            tokens_reserved=0,
            jobs_limit=ctx.settings.ai_default_monthly_jobs_limit,
            tokens_limit=ctx.settings.ai_default_monthly_tokens_limit,
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "period_key"])
    )
    counter = s.execute(
        select(AiQuotaCounter)
        .where(AiQuotaCounter.tenant_id == tenant_id, AiQuotaCounter.period_key == pk)
        .with_for_update()
    ).scalar_one()
    if counter.jobs_reserved + 1 > counter.jobs_limit:
        raise QuotaExceededError("monthly AI job quota exceeded")
    if counter.tokens_reserved + estimated_tokens > counter.tokens_limit:
        raise QuotaExceededError("monthly AI token quota exceeded")
    counter.jobs_reserved += 1
    counter.tokens_reserved += estimated_tokens
    counter.updated_at = _now()
    return counter


SUPPORTED_REVIEW_MODULES = frozenset({"vendors", "contracts", "forms"})
REVIEW_QUEUE_STATUSES = frozenset({"pending", "accepted", "edited", "rejected", "all"})
APPLY_QUEUE_STATUSES = frozenset({"not_applicable", "applied", "apply_failed"})
_SAFE_PROVENANCE_KEYS = (
    "provider_id",
    "model_id",
    "model_version",
    "prompt_template_id",
    "prompt_template_version",
    "prompt_body_hash",
    "routing_decision",
    "redactions",
    "source_document_ids",
    "baseline_refs",
)


def _safe_provenance(prov: Any) -> dict[str, Any]:
    if not isinstance(prov, dict):
        return {}
    return {k: prov[k] for k in _SAFE_PROVENANCE_KEYS if k in prov}


def _queue_item_view(j: AiJob, res: AiResult) -> dict[str, Any]:
    out_json = res.output_json if isinstance(res.output_json, dict) else {}
    findings = out_json.get("findings")
    citations = out_json.get("citations")
    return {
        "result_id": str(res.id),
        "job_id": str(j.id),
        "task_key": j.task_key,
        "subject_module": j.subject_module,
        "subject_kind": j.subject_kind,
        "subject_id": str(j.subject_id),
        "validation_status": res.validation_status,
        "human_review_status": res.human_review_status,
        "apply_status": res.apply_status,
        "apply_supported": is_apply_supported(j.task_key),
        "confidence": float(res.confidence),
        "finding_count": len(findings) if isinstance(findings, list) else 0,
        "citation_count": len(citations) if isinstance(citations, list) else 0,
        "source_document_ids": j.source_document_ids,
        "created_at": res.created_at.isoformat(),
        "applied_at": res.applied_at.isoformat() if res.applied_at else None,
    }


def _job_view(j: AiJob, res: AiResult | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(j.id),
        "task_key": j.task_key,
        "task_version": j.task_version,
        "subject_module": j.subject_module,
        "subject_kind": j.subject_kind,
        "subject_id": str(j.subject_id),
        "source_document_ids": j.source_document_ids,
        "requested_by": str(j.requested_by),
        "routing_policy": j.routing_policy,
        "status": j.status,
        "error_code": j.error_code,
        "created_at": j.created_at.isoformat(),
        "completed_at": j.completed_at.isoformat() if j.completed_at else None,
    }
    if res is not None:
        out["result"] = {
            "id": str(res.id),
            "output_json": res.output_json,
            "confidence": float(res.confidence),
            "validation_status": res.validation_status,
            "human_review_status": res.human_review_status,
            "apply_status": res.apply_status,
            "provenance": res.provenance_json,
            "created_at": res.created_at.isoformat(),
        }
    return out


class AIGateway:
    """Provider-neutral Trust AI Gateway."""

    def __init__(
        self,
        *,
        private_provider: ModelProvider | None = None,
        cloud_provider: ModelProvider | None = None,
        doc_access: DocumentAccessPort | None = None,
        subject_access: SubjectAccessPort | None = None,
        doc_retrieval: DocumentRetrievalPort | None = None,
        apply_port: ApplyResultPort | None = None,
    ) -> None:
        self._private_provider = private_provider
        self._cloud_provider = cloud_provider
        self._doc_access = doc_access
        self._subject_access = subject_access
        self._doc_retrieval = doc_retrieval
        self._apply_port = apply_port

    def _get_private(self, ctx: PlatformContext) -> ModelProvider:
        if self._private_provider is not None:
            return self._private_provider
        if ctx.settings.ai_private_provider == "ollama" and (
            ctx.settings.ai_ollama_base_url or ctx.settings.ai_private_runtime_url
        ):
            return OllamaProvider(ctx.settings)
        if ctx.settings.ai_private_runtime_url:
            return PrivateRuntimeProvider(ctx.settings)
        if ctx.settings.env != "production":
            return DeterministicRuleProvider()
        if ctx.settings.ai_private_provider == "ollama":
            return OllamaProvider(ctx.settings)
        return PrivateRuntimeProvider(ctx.settings)

    def _get_cloud(self, ctx: PlatformContext) -> ModelProvider:
        if self._cloud_provider is not None:
            return self._cloud_provider
        return ApprovedCloudProvider(ctx.settings)

    def submit_job(
        self,
        ctx: PlatformContext,
        p: Principal,
        *,
        task_key: str,
        subject_module: str,
        subject_id: uuid.UUID,
        source_document_ids: list[uuid.UUID],
        idempotency_key: str,
        data_classification: str = "internal",
    ) -> dict[str, Any]:
        task = get_task_definition(task_key)
        if task is None:
            raise ValidationFailed(f"unknown AI task '{task_key}'")
        if data_classification not in ("public", "internal", "confidential", "restricted"):
            raise ValidationFailed("invalid data_classification")
        subject_ctx = _authorize_submission(
            p,
            task,
            subject_module,
            subject_id,
            source_document_ids,
            self._doc_access,
            self._subject_access,
        )
        submitted_state_hash = (
            str(subject_ctx["subject_state_hash"])
            if isinstance(subject_ctx, dict) and subject_ctx.get("subject_state_hash")
            else None
        )
        fp = compute_request_fingerprint(
            task_key=task_key,
            subject_module=subject_module,
            subject_kind=task.subject_kind,
            subject_id=subject_id,
            source_document_ids=source_document_ids,
            data_classification=data_classification,
            subject_state_hash=submitted_state_hash,
        )
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            existing = s.execute(
                select(AiJob).where(
                    AiJob.tenant_id == p.tenant_id,
                    AiJob.idempotency_key == idempotency_key,
                )
            ).scalar_one_or_none()
            if existing is not None:
                if existing.requested_by != p.user_id:
                    raise Conflict("idempotency key belongs to another requester")
                if existing.request_fingerprint != fp:
                    raise Conflict("idempotency key reused with a different request payload")
                res = s.execute(
                    select(AiResult).where(AiResult.job_id == existing.id)
                ).scalar_one_or_none()
                return _job_view(existing, res)

            tenant = s.get(Tenant, p.tenant_id)
            if tenant is None or tenant.status != "active":
                raise Forbidden("tenant is not active")
            decision = evaluate_routing_policy(
                ctx.settings,
                RoutingInput(
                    tenant_routing_policy=tenant.ai_routing_policy,
                    data_classification=data_classification,
                    task_allow_cloud=task.allow_cloud,
                    cloud_zdr_approved=ctx.settings.ai_cloud_zdr_approved,
                ),
            )
            _reserve_quota(s, ctx, p.tenant_id, task.estimated_tokens)
            tpl = s.execute(
                select(PromptTemplate).where(
                    PromptTemplate.task_key == task_key,
                    PromptTemplate.status == "active",
                )
            ).scalar_one_or_none()

            job = AiJob(
                tenant_id=p.tenant_id,
                task_key=task_key,
                task_version=1,
                prompt_template_id=tpl.id if tpl else None,
                prompt_body_hash=tpl.body_hash if tpl else None,
                subject_module=subject_module,
                subject_kind=task.subject_kind,
                subject_id=subject_id,
                source_document_ids=[str(d) for d in source_document_ids],
                requested_by=p.user_id,
                requested_by_kind=p.kind,
                requested_by_user_kind=p.user_kind,
                requested_by_vendor_id=p.vendor_id,
                request_fingerprint=fp,
                routing_policy=decision.effective_policy,
                status="queued",
                idempotency_key=idempotency_key,
            )
            s.add(job)
            s.flush()
            s.add(
                OutboxEvent(
                    tenant_id=p.tenant_id,
                    type="ai.job.requested",
                    schema_version=1,
                    payload={
                        "job_id": str(job.id),
                        "task_key": task_key,
                        "routing_policy": decision.effective_policy,
                        "data_classification": data_classification,
                        **(
                            {"subject_state_hash": submitted_state_hash}
                            if submitted_state_hash is not None
                            else {}
                        ),
                    },
                    correlation_id=p.correlation_id,
                )
            )
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                action="ai.job.requested",
                resource_kind="ai_job",
                resource_id=job.id,
                outcome="success",
                correlation_id=p.correlation_id,
                metadata={"task_key": task_key, "routing_policy": decision.effective_policy},
            )
            return _job_view(job)

    def _rehydrate_actor(self, s: Session, job: AiJob, correlation_id: str) -> Principal | None:
        user = s.get(AppUser, job.requested_by)
        tenant = s.get(Tenant, job.tenant_id)
        if user is None or user.status != "active" or tenant is None or tenant.status != "active":
            return None
        membership = s.execute(
            select(Membership).where(
                Membership.tenant_id == job.tenant_id,
                Membership.user_id == job.requested_by,
                Membership.status == "active",
            )
        ).scalar_one_or_none()
        if membership is None:
            return None
        perm_rows = s.execute(
            select(RolePermission.permission_key)
            .join(MembershipRole, MembershipRole.role_id == RolePermission.role_id)
            .where(
                MembershipRole.membership_id == membership.id,
                MembershipRole.tenant_id == job.tenant_id,
            )
        ).scalars()
        return Principal(
            user_id=user.id,
            tenant_id=job.tenant_id,
            session_id=uuid.UUID(int=0),
            membership_id=membership.id,
            kind=job.requested_by_kind,
            user_kind=membership.user_kind,
            vendor_id=membership.vendor_id,
            permissions=frozenset(perm_rows),
            is_platform_admin=user.is_platform_admin,
            correlation_id=correlation_id,
        )

    def _renew_lease_at(
        self,
        ctx: PlatformContext,
        tenant_id: uuid.UUID,
        job_id: uuid.UUID,
        lease_token: str,
    ) -> datetime | None:
        now = _now()
        new_exp = now + timedelta(seconds=ctx.settings.ai_worker_lease_ttl_seconds)
        with tenant_session(tenant_id, ctx.engine) as s:
            return s.execute(
                update(AiJob)
                .where(
                    AiJob.id == job_id,
                    AiJob.tenant_id == tenant_id,
                    AiJob.status == "running",
                    AiJob.locked_by == lease_token,
                    AiJob.lease_expires_at.is_not(None),
                    AiJob.lease_expires_at > now,
                )
                .values(lease_expires_at=new_exp)
                .returning(AiJob.lease_expires_at)
            ).scalar_one_or_none()

    def renew_lease(
        self,
        ctx: PlatformContext,
        tenant_id: uuid.UUID,
        job_id: uuid.UUID,
        lease_token: str,
    ) -> bool:
        """Atomically extend lease only if the caller holds an active, unexpired lease."""
        return self._renew_lease_at(ctx, tenant_id, job_id, lease_token) is not None

    def _fail_job(
        self,
        ctx: PlatformContext,
        tenant_id: uuid.UUID,
        job_id: uuid.UUID,
        error_code: str,
        correlation_id: str,
        *,
        expected_lease_token: str | None = None,
    ) -> dict[str, Any]:
        now = _now()
        with tenant_session(tenant_id, ctx.engine) as s:
            job = s.execute(
                select(AiJob).where(AiJob.id == job_id).with_for_update()
            ).scalar_one_or_none()
            if job is None:
                raise NotFound("ai job not found")
            if expected_lease_token is not None and (
                job.status != "running"
                or job.locked_by != expected_lease_token
                or job.lease_expires_at is None
                or job.lease_expires_at <= now
            ):
                raise Conflict("worker lost or expired job lease before failing job")
            job.status = "failed"
            job.error_code = error_code
            job.lease_expires_at = None
            job.completed_at = now
            s.add(
                OutboxEvent(
                    tenant_id=tenant_id,
                    type="ai.job.failed",
                    schema_version=1,
                    payload={"job_id": str(job.id), "error_code": error_code},
                    correlation_id=correlation_id,
                )
            )
            return _job_view(job)

    def execute_job(
        self,
        ctx: PlatformContext,
        tenant_id: uuid.UUID,
        job_id: uuid.UUID,
        *,
        worker_id: str = "worker-local",
        data_classification: str = "internal",  # deprecated arg; persisted classification is authoritative
        untrusted_context: str = "",
        correlation_id: str = "worker-exec",
    ) -> dict[str, Any]:
        del data_classification
        # Phase 1: Atomically claim job lease, verify persisted routing context, and rehydrate actor
        now = _now()
        lease_ttl = ctx.settings.ai_worker_lease_ttl_seconds
        max_attempts = 1 + ctx.settings.ai_job_max_retries
        lease_token = f"{worker_id}:{uuid.uuid4().hex[:12]}"
        with tenant_session(tenant_id, ctx.engine) as s:
            job = s.execute(
                select(AiJob).where(AiJob.id == job_id).with_for_update()
            ).scalar_one_or_none()
            if job is None:
                raise NotFound("ai job not found")
            if job.status not in ("queued", "running"):
                res = s.execute(
                    select(AiResult).where(AiResult.job_id == job.id)
                ).scalar_one_or_none()
                return _job_view(job, res)
            if (
                job.status == "running"
                and job.lease_expires_at is not None
                and job.lease_expires_at > now
            ):
                return _job_view(job)
            if job.attempt_count >= max_attempts:
                job.status = "failed"
                job.error_code = "MAX_RETRIES_EXCEEDED"
                job.lease_expires_at = None
                job.completed_at = now
                s.add(
                    OutboxEvent(
                        tenant_id=tenant_id,
                        type="ai.job.failed",
                        schema_version=1,
                        payload={"job_id": str(job.id), "error_code": "MAX_RETRIES_EXCEEDED"},
                        correlation_id=correlation_id,
                    )
                )
                return _job_view(job)

            task = get_task_definition(job.task_key)
            if task is None:
                job.status = "failed"
                job.error_code = "UNKNOWN_TASK"
                job.lease_expires_at = None
                job.completed_at = now
                return _job_view(job)
            rehydrated = self._rehydrate_actor(s, job, correlation_id)
            if rehydrated is None:
                job.status = "failed"
                job.error_code = "ACTOR_AUTHORIZATION_REVOKED"
                job.lease_expires_at = None
                job.completed_at = now
                return _job_view(job)

            doc_id_strs = list(job.source_document_ids)
            doc_uuids = [uuid.UUID(d) for d in doc_id_strs]
            job_req_events = (
                s.execute(
                    select(OutboxEvent).where(
                        OutboxEvent.tenant_id == tenant_id,
                        OutboxEvent.type == "ai.job.requested",
                        OutboxEvent.payload["job_id"].astext == str(job.id),
                    )
                )
                .scalars()
                .all()
            )
            if len(job_req_events) != 1 or not isinstance(job_req_events[0].payload, dict):
                job.status = "failed"
                job.error_code = "ROUTING_CONTEXT_INVALID"
                job.lease_expires_at = None
                job.completed_at = now
                return _job_view(job)

            req_payload = job_req_events[0].payload
            persisted_cls = req_payload.get("data_classification")
            submitted_state_hash: str | None = (
                str(req_payload["subject_state_hash"])
                if req_payload.get("subject_state_hash")
                else None
            )
            if not isinstance(persisted_cls, str) or persisted_cls not in (
                "public",
                "internal",
                "confidential",
                "restricted",
            ):
                job.status = "failed"
                job.error_code = "ROUTING_CONTEXT_INVALID"
                job.lease_expires_at = None
                job.completed_at = now
                return _job_view(job)

            # Unkeyed consistency check against immutable request_fingerprint (not a DB-attacker MAC)
            expected_fp = compute_request_fingerprint(
                task_key=job.task_key,
                subject_module=job.subject_module,
                subject_kind=job.subject_kind,
                subject_id=job.subject_id,
                source_document_ids=doc_uuids,
                data_classification=persisted_cls,
                subject_state_hash=submitted_state_hash,
            )
            if expected_fp != job.request_fingerprint:
                job.status = "failed"
                job.error_code = "ROUTING_CONTEXT_INVALID"
                job.lease_expires_at = None
                job.completed_at = now
                return _job_view(job)

            tpl = get_active_template(s, job.task_key)
            tenant = s.get(Tenant, tenant_id)
            assert tenant is not None
            decision = evaluate_routing_policy(
                ctx.settings,
                RoutingInput(
                    tenant_routing_policy=tenant.ai_routing_policy,
                    data_classification=persisted_cls,
                    task_allow_cloud=task.allow_cloud,
                    cloud_zdr_approved=ctx.settings.ai_cloud_zdr_approved,
                ),
            )
            if job.routing_policy == "private_only" and decision.tier == "cloud":
                decision = RoutingDecision(
                    "private", "private_only", "submission_routing_policy_private_only"
                )
            job.status = "running"
            job.locked_by = lease_token
            job.lease_expires_at = now + timedelta(seconds=lease_ttl)
            job.attempt_count += 1
            job.started_at = job.started_at or now
            job.prompt_template_id = tpl.id
            job.prompt_body_hash = tpl.body_hash

            subject_module = job.subject_module
            subject_kind = job.subject_kind
            subject_id = job.subject_id
            routing_policy_at_submit = job.routing_policy
            tpl_snapshot = PromptTemplate(
                id=tpl.id,
                task_key=tpl.task_key,
                version=tpl.version,
                system_prompt=tpl.system_prompt,
                user_template=tpl.user_template,
                output_schema_version=tpl.output_schema_version,
                body_hash=tpl.body_hash,
                status=tpl.status,
            )

        # Phase 2: Authorize subject/docs, retrieve FTS chunks, redact, and invoke ModelProvider
        try:
            subject_ctx = _authorize_submission(
                rehydrated,
                task,
                subject_module,
                subject_id,
                doc_uuids,
                self._doc_access,
                self._subject_access,
            )
        except (Forbidden, NotFound):
            return self._fail_job(
                ctx,
                tenant_id,
                job_id,
                "ACTOR_AUTHORIZATION_REVOKED",
                correlation_id,
                expected_lease_token=lease_token,
            )
        except DomainError as exc:
            return self._fail_job(
                ctx,
                tenant_id,
                job_id,
                exc.code,
                correlation_id,
                expected_lease_token=lease_token,
            )

        live_state_hash = (
            str(subject_ctx["subject_state_hash"])
            if isinstance(subject_ctx, dict) and subject_ctx.get("subject_state_hash")
            else None
        )
        if submitted_state_hash is not None and live_state_hash != submitted_state_hash:
            return self._fail_job(
                ctx,
                tenant_id,
                job_id,
                "STALE_SUBJECT_STATE",
                correlation_id,
                expected_lease_token=lease_token,
            )

        doc_text = untrusted_context
        retrieved_chunks: list[DocumentChunkRef] = []
        if not doc_text and self._doc_access is not None and self._doc_retrieval is not None:
            actor_snap = _to_actor_snapshot(rehydrated)
            chunk_blocks: list[str] = []
            try:
                for doc_uuid in doc_uuids:
                    rel_ref = self._doc_access.authorize_and_get_released(
                        actor_snap, subject_module, doc_uuid, expected_subject_id=subject_id
                    )
                    chunks = self._doc_retrieval.search_chunks(
                        actor_snap, subject_module, doc_uuid, rel_ref.sha256, limit=10
                    )
                    retrieved_chunks.extend(chunks)
                    for ch in chunks:
                        chunk_blocks.append(
                            f"[doc={ch.source_document_id} sha256={ch.source_sha256} "
                            f"page={ch.page_no} chunk={ch.chunk_id}]\n{ch.text}"
                        )
            except DomainError as exc:
                return self._fail_job(
                    ctx,
                    tenant_id,
                    job_id,
                    exc.code,
                    correlation_id,
                    expected_lease_token=lease_token,
                )
            doc_text = "\n\n".join(chunk_blocks)

        subject_str = (
            json.dumps(subject_ctx, sort_keys=True)
            if subject_ctx
            else f"module={subject_module} kind={subject_kind} id={subject_id}"
        )
        redaction_counts: dict[str, int] = {}
        if decision.tier == "cloud":
            try:
                red_doc = redact_for_cloud(doc_text)
                red_subj = redact_for_cloud(subject_str)
            except Exception:
                return self._fail_job(
                    ctx,
                    tenant_id,
                    job_id,
                    "REDACTION_FAILED",
                    correlation_id,
                    expected_lease_token=lease_token,
                )
            doc_text = red_doc.text
            subject_str = red_subj.text
            redaction_counts = {
                k: red_doc.counts.get(k, 0) + red_subj.counts.get(k, 0)
                for k in (set(red_doc.counts) | set(red_subj.counts))
            }

        sys_prompt, usr_prompt = render_prompt(
            tpl_snapshot,
            subject_context=subject_str,
            untrusted_documents=doc_text,
        )
        provider = self._get_cloud(ctx) if decision.tier == "cloud" else self._get_private(ctx)
        if decision.tier == "cloud":
            model_id = ctx.settings.ai_cloud_model
        elif isinstance(provider, OllamaProvider):
            model_id = ctx.settings.ai_ollama_model
        else:
            model_id = ctx.settings.ai_private_runtime_model
        renewed_exp = self._renew_lease_at(ctx, tenant_id, job_id, lease_token)
        if renewed_exp is None:
            raise Conflict("worker lost or expired job lease before provider execution")
        remaining_seconds = (renewed_exp - _now()).total_seconds() - _LEASE_SAFETY_MARGIN_SECONDS
        if remaining_seconds <= 0.0:
            return self._fail_job(
                ctx,
                tenant_id,
                job_id,
                "INSUFFICIENT_LEASE_TIME",
                correlation_id,
                expected_lease_token=lease_token,
            )
        bounded_timeout = min(
            ctx.settings.ai_provider_timeout_seconds,
            remaining_seconds,
        )
        try:
            resp = provider.generate(
                ModelRequest(
                    task_key=task.task_key,
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                    model_id=model_id,
                    timeout_seconds=bounded_timeout,
                )
            )
        except DomainError as exc:
            return self._fail_job(
                ctx,
                tenant_id,
                job_id,
                exc.code,
                correlation_id,
                expected_lease_token=lease_token,
            )

        live_state_hash = (
            str(subject_ctx["subject_state_hash"])
            if isinstance(subject_ctx, dict) and subject_ctx.get("subject_state_hash")
            else None
        )
        if submitted_state_hash is not None and live_state_hash != submitted_state_hash:
            return self._fail_job(
                ctx,
                tenant_id,
                job_id,
                "STALE_SUBJECT_STATE",
                correlation_id,
                expected_lease_token=lease_token,
            )

        # Phase 3: Validate output & persist result + usage + outbox atomically
        raw_baselines = subject_ctx.get("baseline_refs") if isinstance(subject_ctx, dict) else None
        baseline_snapshot = [
            {k: b[k] for k in ("kind", "id", "version_no", "status", "body_sha256") if k in b}
            for b in (raw_baselines or [])
            if isinstance(b, dict)
        ]
        valid, validated_payload = validate_model_output(
            task,
            resp,
            set(doc_id_strs),
            retrieved_chunks=retrieved_chunks or None,
            baseline_refs=raw_baselines if isinstance(raw_baselines, list) else None,
        )
        now = _now()
        with tenant_session(tenant_id, ctx.engine) as s:
            job = s.execute(
                select(AiJob).where(AiJob.id == job_id).with_for_update()
            ).scalar_one_or_none()
            assert job is not None
            if (
                job.status != "running"
                or job.locked_by != lease_token
                or job.lease_expires_at is None
                or job.lease_expires_at <= now
            ):
                raise Conflict("worker lost or expired job lease before completion")
            if not valid:
                job.status = "rejected_invalid"
                job.error_code = "INVALID_AI_OUTPUT"
                job.lease_expires_at = None
                job.completed_at = now
                res = AiResult(
                    tenant_id=tenant_id,
                    job_id=job.id,
                    output_json=validated_payload,
                    confidence=Decimal("0.0000"),
                    validation_status="invalid",
                    human_review_status="not_required",
                    apply_status="not_applicable",
                    provenance_json={
                        "provider_id": resp.provider_id,
                        "model_id": resp.model_id,
                        "model_version": resp.model_version,
                        "prompt_template_id": str(tpl_snapshot.id),
                        "prompt_template_version": tpl_snapshot.version,
                        "prompt_body_hash": tpl_snapshot.body_hash,
                        "routing_decision": decision.reason,
                        "data_classification": persisted_cls,
                        "routing_policy_at_submit": routing_policy_at_submit,
                        "redactions": redaction_counts,
                    },
                )
                s.add(res)
                s.flush()
                return _job_view(job, res)

            job.status = "needs_review" if task.requires_human_review else "succeeded"
            job.lease_expires_at = None
            job.completed_at = now
            res = AiResult(
                tenant_id=tenant_id,
                job_id=job.id,
                output_json=validated_payload,
                confidence=Decimal(str(round(float(validated_payload["confidence"]), 4))),
                validation_status="valid",
                human_review_status="pending" if task.requires_human_review else "not_required",
                apply_status="not_applicable",
                provenance_json={
                    "provider_id": resp.provider_id,
                    "model_id": resp.model_id,
                    "model_version": resp.model_version,
                    "prompt_template_id": str(tpl_snapshot.id),
                    "prompt_template_version": tpl_snapshot.version,
                    "prompt_body_hash": tpl_snapshot.body_hash,
                    "routing_decision": decision.reason,
                    "data_classification": persisted_cls,
                    "routing_policy_at_submit": routing_policy_at_submit,
                    "redactions": redaction_counts,
                    "source_document_ids": doc_id_strs,
                    **({"baseline_refs": baseline_snapshot} if baseline_snapshot else {}),
                    **(
                        {"subject_state_hash": live_state_hash}
                        if live_state_hash is not None
                        else {}
                    ),
                },
            )
            s.add(res)
            s.add(
                AiUsageLedger(
                    tenant_id=tenant_id,
                    job_id=job.id,
                    provider_id=resp.provider_id,
                    model_id=resp.model_id,
                    input_tokens=resp.input_tokens,
                    output_tokens=resp.output_tokens,
                    estimated_cost_usd=resp.estimated_cost_usd,
                )
            )
            s.flush()
            s.add(
                OutboxEvent(
                    tenant_id=tenant_id,
                    type="ai.job.completed",
                    schema_version=1,
                    payload={"job_id": str(job.id), "result_id": str(res.id), "status": job.status},
                    correlation_id=correlation_id,
                )
            )
            return _job_view(job, res)

    def get_job(self, ctx: PlatformContext, p: Principal, job_id: uuid.UUID) -> dict[str, Any]:
        authorize(p, "ai.job.read")
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            job = s.get(AiJob, job_id)
            if job is None:
                raise NotFound("ai job not found")
            if p.user_kind == "external" and job.requested_by != p.user_id:
                raise Forbidden("external account cannot view another user's AI job")
            res = s.execute(select(AiResult).where(AiResult.job_id == job.id)).scalar_one_or_none()
            return _job_view(job, res)

    def list_jobs(
        self,
        ctx: PlatformContext,
        p: Principal,
        *,
        status: str | None = None,
        task_key: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        authorize(p, "ai.job.read")
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            q = select(AiJob)
            if p.user_kind == "external":
                q = q.where(AiJob.requested_by == p.user_id)
            if status:
                q = q.where(AiJob.status == status)
            if task_key:
                q = q.where(AiJob.task_key == task_key)
            rows = s.execute(q.order_by(AiJob.created_at.desc()).limit(min(limit, 100))).scalars()
            return [_job_view(j) for j in rows]

    def cancel_job(self, ctx: PlatformContext, p: Principal, job_id: uuid.UUID) -> dict[str, Any]:
        authorize(p, "ai.job.create")
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            job = s.execute(
                select(AiJob).where(AiJob.id == job_id).with_for_update()
            ).scalar_one_or_none()
            if job is None:
                raise NotFound("ai job not found")
            if p.user_kind == "external" and job.requested_by != p.user_id:
                raise Forbidden("cannot cancel another user's AI job")
            if job.status != "queued":
                raise Conflict(f"cannot cancel job in status '{job.status}'")
            job.status = "cancelled"
            job.completed_at = _now()
            return _job_view(job)

    def get_usage(self, ctx: PlatformContext, p: Principal) -> dict[str, Any]:
        authorize(p, "ai.job.read")
        pk = _period_key()
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            counter = s.execute(
                select(AiQuotaCounter).where(
                    AiQuotaCounter.tenant_id == p.tenant_id,
                    AiQuotaCounter.period_key == pk,
                )
            ).scalar_one_or_none()
            if counter is None:
                return {
                    "period_key": pk,
                    "jobs_reserved": 0,
                    "tokens_reserved": 0,
                    "jobs_limit": ctx.settings.ai_default_monthly_jobs_limit,
                    "tokens_limit": ctx.settings.ai_default_monthly_tokens_limit,
                }
            return {
                "period_key": counter.period_key,
                "jobs_reserved": counter.jobs_reserved,
                "tokens_reserved": counter.tokens_reserved,
                "jobs_limit": counter.jobs_limit,
                "tokens_limit": counter.tokens_limit,
            }

    def get_review_queue(
        self,
        ctx: PlatformContext,
        p: Principal,
        *,
        subject_module: str | None = None,
        task_key: str | None = None,
        human_review_status: str | None = None,
        apply_status: str | None = None,
        subject_id: uuid.UUID | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict[str, Any]:
        authorize(p, "ai.result.review")
        if p.user_kind == "external":
            raise Forbidden("external accounts cannot access the internal AI review queue")
        if limit < 1 or limit > 100:
            raise ValidationFailed("limit must be between 1 and 100")
        if offset < 0:
            raise ValidationFailed("offset must be >= 0")
        if subject_module is not None and subject_module not in SUPPORTED_REVIEW_MODULES:
            raise ValidationFailed(
                f"subject_module must be one of: {', '.join(sorted(SUPPORTED_REVIEW_MODULES))}"
            )
        effective_review_status = human_review_status or "pending"
        if effective_review_status not in REVIEW_QUEUE_STATUSES:
            raise ValidationFailed(
                f"human_review_status must be one of: {', '.join(sorted(REVIEW_QUEUE_STATUSES))}"
            )
        if apply_status is not None and apply_status not in APPLY_QUEUE_STATUSES:
            raise ValidationFailed(
                f"apply_status must be one of: {', '.join(sorted(APPLY_QUEUE_STATUSES))}"
            )

        filters: list[Any] = [
            AiJob.subject_module.in_(SUPPORTED_REVIEW_MODULES),
            AiResult.validation_status == "valid",
            AiResult.human_review_status != "not_required",
        ]
        if subject_module is not None:
            filters.append(AiJob.subject_module == subject_module)
        if task_key is not None:
            filters.append(AiJob.task_key == task_key)
        if effective_review_status != "all":
            filters.append(AiResult.human_review_status == effective_review_status)
        if apply_status is not None:
            filters.append(AiResult.apply_status == apply_status)
        if subject_id is not None:
            filters.append(AiJob.subject_id == subject_id)
        if date_from is not None:
            filters.append(AiResult.created_at >= date_from)
        if date_to is not None:
            filters.append(AiResult.created_at <= date_to)

        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            total = int(
                s.execute(
                    select(func.count(AiResult.id))
                    .select_from(AiResult)
                    .join(AiJob, AiJob.id == AiResult.job_id)
                    .where(*filters)
                ).scalar_one()
            )
            rows = s.execute(
                select(AiJob, AiResult)
                .join(AiJob, AiJob.id == AiResult.job_id)
                .where(*filters)
                .order_by(AiResult.created_at.desc(), AiResult.id.desc())
                .limit(limit)
                .offset(offset)
            ).all()

            mod_rows = s.execute(
                select(AiJob.subject_module, func.count(AiResult.id))
                .select_from(AiResult)
                .join(AiJob, AiJob.id == AiResult.job_id)
                .where(*filters)
                .group_by(AiJob.subject_module)
            ).all()
            status_rows = s.execute(
                select(AiResult.human_review_status, func.count(AiResult.id))
                .select_from(AiResult)
                .join(AiJob, AiJob.id == AiResult.job_id)
                .where(*filters)
                .group_by(AiResult.human_review_status)
            ).all()

            return {
                "items": [_queue_item_view(j, r) for j, r in rows],
                "total": total,
                "limit": limit,
                "offset": offset,
                "summary": {
                    "by_module": {str(m): int(c) for m, c in mod_rows},
                    "by_review_status": {str(st): int(c) for st, c in status_rows},
                },
            }

    def get_result_detail(
        self,
        ctx: PlatformContext,
        p: Principal,
        result_id: uuid.UUID,
    ) -> dict[str, Any]:
        authorize(p, "ai.result.review")
        if p.user_kind == "external":
            raise Forbidden("external accounts cannot view internal AI review details")

        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            res = s.get(AiResult, result_id)
            if res is None:
                raise NotFound("ai result not found")
            job = s.get(AiJob, res.job_id)
            if job is None or job.subject_module not in SUPPORTED_REVIEW_MODULES:
                raise NotFound("ai result not found")
            review_rows = (
                s.execute(
                    select(AiReview)
                    .where(AiReview.result_id == res.id)
                    .order_by(AiReview.reviewed_at.asc(), AiReview.id.asc())
                )
                .scalars()
                .all()
            )
            out_json = dict(res.output_json) if isinstance(res.output_json, dict) else {}
            prov_json = dict(res.provenance_json) if isinstance(res.provenance_json, dict) else {}
            subject_module = job.subject_module
            subject_kind = job.subject_kind
            subject_id = job.subject_id
            task_key = job.task_key
            doc_id_strs = list(job.source_document_ids)
            detail_payload: dict[str, Any] = {
                "result_id": str(res.id),
                "job_id": str(job.id),
                "task_key": task_key,
                "subject_module": subject_module,
                "subject_kind": subject_kind,
                "subject_id": str(subject_id),
                "validation_status": res.validation_status,
                "human_review_status": res.human_review_status,
                "apply_status": res.apply_status,
                "apply_supported": is_apply_supported(task_key),
                "confidence": float(res.confidence),
                "confidence_advisory_note": (
                    "Model confidence is an advisory signal only, not a calibrated probability."
                ),
                "summary": out_json.get("summary"),
                "findings": out_json.get("findings", []),
                "citations": out_json.get("citations", []),
                "provenance": _safe_provenance(prov_json),
                "reviews": [
                    {
                        "id": str(rv.id),
                        "reviewer_id": str(rv.reviewer_id),
                        "decision": rv.decision,
                        "edited_output": rv.edited_output_json,
                        "reason": rv.reason,
                        "reviewed_at": rv.reviewed_at.isoformat(),
                    }
                    for rv in review_rows
                ],
                "created_at": res.created_at.isoformat(),
                "applied_at": res.applied_at.isoformat() if res.applied_at else None,
            }

        is_stale = False
        stale_reason: str | None = None
        actor = _to_actor_snapshot(p)
        recorded_state_hash = prov_json.get("subject_state_hash")

        if self._subject_access is not None:
            try:
                live_ctx = self._subject_access.authorize_subject(
                    actor,
                    subject_module,
                    subject_id,
                    task_key=task_key,
                )
                if (
                    recorded_state_hash is not None
                    and live_ctx.get("subject_state_hash") != recorded_state_hash
                ):
                    is_stale = True
                    stale_reason = "subject state changed since analysis"
            except DomainError:
                is_stale = True
                stale_reason = "subject unavailable or state changed"

        if not is_stale and doc_id_strs and self._doc_access is not None:
            for raw_doc_id in doc_id_strs:
                try:
                    self._doc_access.authorize_and_get_released(
                        actor,
                        subject_module,
                        uuid.UUID(raw_doc_id),
                        expected_subject_id=subject_id,
                    )
                except DomainError:
                    is_stale = True
                    stale_reason = "source document unavailable or no longer released"
                    break

        detail_payload["is_stale"] = is_stale
        detail_payload["stale_reason"] = stale_reason
        return detail_payload

    def review_result(
        self,
        ctx: PlatformContext,
        p: Principal,
        result_id: uuid.UUID,
        *,
        decision: str,
        edited_output: dict[str, Any] | None = None,
        reason: str | None = None,
        apply_to_record: bool = False,
        finding_index: int | None = None,
    ) -> dict[str, Any]:
        authorize(p, "ai.result.review")
        if decision not in ("accepted", "edited", "rejected"):
            raise ValidationFailed("decision must be accepted, edited, or rejected")
        if decision == "edited" and not edited_output:
            raise ValidationFailed("edited_output is required when decision is edited")
        if finding_index is not None and (isinstance(finding_index, bool) or finding_index < 0):
            raise ValidationFailed("finding_index must be a non-negative integer")

        if self._subject_access is not None:
            with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s_pre:
                res_pre = s_pre.get(AiResult, result_id)
                if res_pre is None:
                    raise NotFound("ai result not found")
                job_pre = s_pre.get(AiJob, res_pre.job_id)
                if job_pre is None:
                    raise NotFound("parent ai job not found")
                recorded_state_hash = (
                    res_pre.provenance_json.get("subject_state_hash")
                    if isinstance(res_pre.provenance_json, dict)
                    else None
                )
                pre_module = job_pre.subject_module
                pre_subject_id = job_pre.subject_id
                pre_task_key = job_pre.task_key
            if recorded_state_hash is not None:
                live_ctx = self._subject_access.authorize_subject(
                    _to_actor_snapshot(p),
                    pre_module,
                    pre_subject_id,
                    task_key=pre_task_key,
                )
                if live_ctx.get("subject_state_hash") != recorded_state_hash:
                    raise Conflict(
                        "submission answers or form version changed since analysis; result is stale"
                    )

        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            res = s.execute(
                select(AiResult).where(AiResult.id == result_id).with_for_update()
            ).scalar_one_or_none()
            if res is None:
                raise NotFound("ai result not found")
            if res.human_review_status != "pending":
                raise Conflict(f"ai result already reviewed ({res.human_review_status})")
            job = s.get(AiJob, res.job_id)
            if job is None:
                raise NotFound("parent ai job not found")

            rev = AiReview(
                tenant_id=p.tenant_id,
                result_id=res.id,
                reviewer_id=p.user_id,
                decision=decision,
                edited_output_json=edited_output,
                reason=reason,
            )
            s.add(rev)
            s.flush()
            res.human_review_status = decision
            selected_finding_index: int | None = None
            if apply_to_record and decision in ("accepted", "edited"):
                if not is_apply_supported(job.task_key):
                    raise Forbidden(
                        f"task '{job.task_key}' is advisory-only and cannot apply changes"
                    )
                if self._apply_port is None:
                    raise ValidationFailed(
                        "target apply handler is not configured for this gateway"
                    )
                if job.task_key == "contract_clause_identification":
                    if decision == "accepted":
                        findings = res.output_json.get("findings")
                        if not isinstance(findings, list) or len(findings) == 0:
                            raise ValidationFailed("no findings available to apply")
                        if finding_index is None:
                            if len(findings) != 1:
                                raise ValidationFailed(
                                    "finding_index is required when multiple findings exist"
                                )
                            selected_finding_index = 0
                        else:
                            if finding_index >= len(findings):
                                raise ValidationFailed("finding_index is out of range")
                            selected_finding_index = finding_index
                        try:
                            validated_finding = ContractClauseIdentificationFinding.model_validate(
                                findings[selected_finding_index]
                            )
                        except PydanticValidationError as exc:
                            raise ValidationFailed(
                                f"selected finding is invalid: {exc.errors()[0]['msg']}"
                            ) from exc
                        payload = {
                            "clause_type": validated_finding.clause_type,
                            "title": validated_finding.title,
                            "body": validated_finding.body,
                        }
                    else:
                        assert edited_output is not None
                        ct = edited_output.get("clause_type")
                        ti = edited_output.get("title")
                        bd = edited_output.get("body")
                        if (
                            not isinstance(ct, str)
                            or not ct.strip()
                            or not isinstance(ti, str)
                            or not ti.strip()
                            or not isinstance(bd, str)
                            or not bd.strip()
                        ):
                            raise ValidationFailed(
                                "edited_output for contract_clause_identification requires "
                                "non-empty clause_type, title, and body"
                            )
                        payload = {
                            "clause_type": ct.strip(),
                            "title": ti.strip(),
                            "body": bd.strip(),
                        }
                else:
                    payload = edited_output if edited_output is not None else res.output_json
                applied = self._apply_port.apply(
                    s,
                    _to_actor_snapshot(p),
                    task_key=job.task_key,
                    subject_kind=job.subject_kind,
                    subject_id=job.subject_id,
                    source_document_ids=tuple(uuid.UUID(d) for d in job.source_document_ids),
                    payload=payload,
                )
                if not applied:
                    raise ValidationFailed("AI result could not be applied to target record")
                res.apply_status = "applied"
                res.applied_at = _now()

            review_meta: dict[str, Any] = {
                "review_id": str(rev.id),
                "decision": decision,
                "apply_status": res.apply_status,
            }
            if selected_finding_index is not None:
                review_meta["selected_finding_index"] = selected_finding_index

            s.add(
                OutboxEvent(
                    tenant_id=p.tenant_id,
                    type="ai.result.reviewed",
                    schema_version=1,
                    payload={
                        "result_id": str(res.id),
                        "job_id": str(job.id),
                        **review_meta,
                    },
                    correlation_id=p.correlation_id,
                )
            )
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                action="ai.result.reviewed",
                resource_kind="ai_result",
                resource_id=res.id,
                outcome="success",
                correlation_id=p.correlation_id,
                metadata=review_meta,
            )
            out: dict[str, Any] = {
                "result_id": str(res.id),
                "job_id": str(job.id),
                "human_review_status": res.human_review_status,
                "apply_status": res.apply_status,
            }
            if selected_finding_index is not None:
                out["selected_finding_index"] = selected_finding_index
            return out
