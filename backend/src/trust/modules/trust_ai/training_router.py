"""AI Fine-tuning and Model Training Pipeline HTTP API (B-09)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from trust.modules.trust_ai import training_service as svc
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal

router = APIRouter(prefix="/api/v1/ai/training", tags=["ai-training"])


class DatasetIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    source_type: str = Field(default="curated", max_length=40)
    sample_count: int = Field(default=0, ge=0)
    storage_key: str | None = Field(default=None, max_length=300)


class TrainingJobIn(BaseModel):
    dataset_id: uuid.UUID
    base_model: str = Field(min_length=1, max_length=120)
    target_model_name: str = Field(min_length=1, max_length=120)
    framework: str = Field(default="lora", max_length=40)
    hyperparams_json: dict[str, Any] = Field(default_factory=dict)


class ModelVersionIn(BaseModel):
    model_name: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=40)
    training_job_id: uuid.UUID | None = None
    eval_score: float | None = Field(default=None, ge=0.0, le=1.0)
    eval_report_json: dict[str, Any] = Field(default_factory=dict)


@router.post("/datasets", status_code=201)
def register_dataset(
    body: DatasetIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return svc.register_dataset(
        get_ctx(request),
        p,
        name=body.name,
        description=body.description,
        source_type=body.source_type,
        sample_count=body.sample_count,
        storage_key=body.storage_key,
    )


@router.get("/datasets")
def list_datasets(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return svc.list_datasets(get_ctx(request), p)


@router.post("/jobs", status_code=201)
def create_training_job(
    body: TrainingJobIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return svc.create_training_job(
        get_ctx(request),
        p,
        dataset_id=body.dataset_id,
        base_model=body.base_model,
        target_model_name=body.target_model_name,
        framework=body.framework,
        hyperparams_json=body.hyperparams_json,
    )


@router.get("/jobs")
def list_training_jobs(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return svc.list_training_jobs(get_ctx(request), p)


@router.post("/models", status_code=201)
def register_model_version(
    body: ModelVersionIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return svc.register_model_version(
        get_ctx(request),
        p,
        model_name=body.model_name,
        version=body.version,
        training_job_id=body.training_job_id,
        eval_score=body.eval_score,
        eval_report_json=body.eval_report_json,
    )


@router.get("/models")
def list_model_versions(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return svc.list_model_versions(get_ctx(request), p)


@router.post("/models/{model_id}/deploy")
def deploy_model_version(
    model_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return svc.deploy_model_version(get_ctx(request), p, model_id)


@router.post("/models/{model_id}/rollback")
def rollback_model_version(
    model_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return svc.rollback_model_version(get_ctx(request), p, model_id)
