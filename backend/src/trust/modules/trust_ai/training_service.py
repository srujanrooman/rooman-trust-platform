"""AI Fine-tuning and Model Training Pipeline service (B-09)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from trust.modules.trust_ai.training_models import (
    AiModelVersion,
    AiTrainingDataset,
    AiTrainingJob,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed

VALID_FRAMEWORKS = frozenset({"lora", "qlora", "full", "ollama_modelfile"})
VALID_JOB_STATUSES = frozenset({"queued", "running", "completed", "failed", "cancelled"})


def _dataset_view(d: AiTrainingDataset) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "tenant_id": str(d.tenant_id),
        "name": d.name,
        "description": d.description,
        "source_type": d.source_type,
        "sample_count": d.sample_count,
        "storage_key": d.storage_key,
        "status": d.status,
        "created_by": str(d.created_by),
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


def _job_view(j: AiTrainingJob) -> dict[str, Any]:
    return {
        "id": str(j.id),
        "tenant_id": str(j.tenant_id),
        "dataset_id": str(j.dataset_id),
        "base_model": j.base_model,
        "target_model_name": j.target_model_name,
        "framework": j.framework,
        "hyperparams_json": j.hyperparams_json,
        "status": j.status,
        "metrics_json": j.metrics_json,
        "started_at": j.started_at.isoformat() if j.started_at else None,
        "completed_at": j.completed_at.isoformat() if j.completed_at else None,
        "created_by": str(j.created_by),
        "created_at": j.created_at.isoformat() if j.created_at else None,
    }


def _model_view(m: AiModelVersion) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "tenant_id": str(m.tenant_id),
        "model_name": m.model_name,
        "version": m.version,
        "training_job_id": str(m.training_job_id) if m.training_job_id else None,
        "eval_score": m.eval_score,
        "eval_report_json": m.eval_report_json,
        "status": m.status,
        "deployed_at": m.deployed_at.isoformat() if m.deployed_at else None,
        "created_by": str(m.created_by),
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def register_dataset(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    description: str | None = None,
    source_type: str = "curated",
    sample_count: int = 0,
    storage_key: str | None = None,
) -> dict[str, Any]:
    authorize(p, "ai.job.create")
    clean_name = name.strip()
    if not clean_name:
        raise ValidationFailed("dataset name is required")
    now = datetime.now(UTC)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        ds = AiTrainingDataset(
            id=uuid.uuid4(),
            tenant_id=p.tenant_id,
            name=clean_name,
            description=description.strip() if description else None,
            source_type=source_type,
            sample_count=sample_count,
            storage_key=storage_key,
            status="ready",
            created_by=p.user_id,
            created_at=now,
        )
        s.add(ds)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="ai.dataset.registered",
            resource_kind="ai_training_dataset",
            resource_id=ds.id,
            outcome="success",
            correlation_id=p.correlation_id,
        )
        return _dataset_view(ds)


def list_datasets(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "ai.job.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = list(
            s.execute(
                select(AiTrainingDataset)
                .where(AiTrainingDataset.tenant_id == p.tenant_id)
                .order_by(AiTrainingDataset.created_at.desc())
            ).scalars()
        )
        return {"items": [_dataset_view(d) for d in rows]}


def create_training_job(
    ctx: PlatformContext,
    p: Principal,
    *,
    dataset_id: uuid.UUID,
    base_model: str,
    target_model_name: str,
    framework: str = "lora",
    hyperparams_json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    authorize(p, "ai.job.create")
    if framework not in VALID_FRAMEWORKS:
        raise ValidationFailed("invalid training framework")
    now = datetime.now(UTC)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        ds = s.execute(
            select(AiTrainingDataset).where(
                AiTrainingDataset.id == dataset_id,
                AiTrainingDataset.tenant_id == p.tenant_id,
            )
        ).scalar_one_or_none()
        if ds is None:
            raise NotFound("training dataset not found")
        job = AiTrainingJob(
            id=uuid.uuid4(),
            tenant_id=p.tenant_id,
            dataset_id=ds.id,
            base_model=base_model.strip(),
            target_model_name=target_model_name.strip(),
            framework=framework,
            hyperparams_json=hyperparams_json or {},
            status="queued",
            metrics_json={},
            created_by=p.user_id,
            created_at=now,
        )
        s.add(job)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="ai.training_job.created",
            resource_kind="ai_training_job",
            resource_id=job.id,
            outcome="success",
            correlation_id=p.correlation_id,
        )
        return _job_view(job)


def list_training_jobs(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "ai.job.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = list(
            s.execute(
                select(AiTrainingJob)
                .where(AiTrainingJob.tenant_id == p.tenant_id)
                .order_by(AiTrainingJob.created_at.desc())
            ).scalars()
        )
        return {"items": [_job_view(j) for j in rows]}


def register_model_version(
    ctx: PlatformContext,
    p: Principal,
    *,
    model_name: str,
    version: str,
    training_job_id: uuid.UUID | None = None,
    eval_score: float | None = None,
    eval_report_json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    authorize(p, "tenant.admin")
    now = datetime.now(UTC)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        mv = AiModelVersion(
            id=uuid.uuid4(),
            tenant_id=p.tenant_id,
            model_name=model_name.strip(),
            version=version.strip(),
            training_job_id=training_job_id,
            eval_score=eval_score,
            eval_report_json=eval_report_json or {},
            status="registered",
            created_by=p.user_id,
            created_at=now,
        )
        s.add(mv)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="ai.model_version.registered",
            resource_kind="ai_model_version",
            resource_id=mv.id,
            outcome="success",
            correlation_id=p.correlation_id,
        )
        return _model_view(mv)


def list_model_versions(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "ai.job.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = list(
            s.execute(
                select(AiModelVersion)
                .where(AiModelVersion.tenant_id == p.tenant_id)
                .order_by(AiModelVersion.created_at.desc())
            ).scalars()
        )
        return {"items": [_model_view(m) for m in rows]}


def deploy_model_version(ctx: PlatformContext, p: Principal, model_id: uuid.UUID) -> dict[str, Any]:
    authorize(p, "tenant.admin")
    now = datetime.now(UTC)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        mv = s.execute(
            select(AiModelVersion).where(
                AiModelVersion.id == model_id,
                AiModelVersion.tenant_id == p.tenant_id,
            )
        ).scalar_one_or_none()
        if mv is None:
            raise NotFound("model version not found")
        mv.status = "deployed"
        mv.deployed_at = now
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="ai.model_version.deployed",
            resource_kind="ai_model_version",
            resource_id=mv.id,
            outcome="success",
            correlation_id=p.correlation_id,
        )
        return _model_view(mv)


def rollback_model_version(
    ctx: PlatformContext, p: Principal, model_id: uuid.UUID
) -> dict[str, Any]:
    authorize(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        mv = s.execute(
            select(AiModelVersion).where(
                AiModelVersion.id == model_id,
                AiModelVersion.tenant_id == p.tenant_id,
            )
        ).scalar_one_or_none()
        if mv is None:
            raise NotFound("model version not found")
        mv.status = "rolled_back"
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="ai.model_version.rolled_back",
            resource_kind="ai_model_version",
            resource_id=mv.id,
            outcome="success",
            correlation_id=p.correlation_id,
        )
        return _model_view(mv)
