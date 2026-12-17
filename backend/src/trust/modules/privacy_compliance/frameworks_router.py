"""GRC frameworks, mappings and coverage (/api/v1/privacy/frameworks, /mappings)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.modules.privacy_compliance import frameworks
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal

router = APIRouter(prefix="/api/v1/privacy", tags=["grc"])


class BuiltinFrameworkIn(BaseModel):
    pack_key: str = Field(min_length=2, max_length=40)
    evidence_max_age_days: int = Field(default=365, ge=1, le=3650)


class RequirementIn(BaseModel):
    ref: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=300)
    category: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=4000)


class CustomFrameworkIn(BaseModel):
    key: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=40)
    requirements: list[RequirementIn] = Field(min_length=1, max_length=frameworks.MAX_REQUIREMENTS)
    evidence_max_age_days: int = Field(default=365, ge=1, le=3650)


class MappingIn(BaseModel):
    control_id: uuid.UUID
    requirement_id: uuid.UUID
    rationale: str = Field(min_length=1, max_length=1000)


class MappingDecisionIn(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    reason: str | None = Field(default=None, max_length=1000)


@router.get("/frameworks")
def list_frameworks(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return {"items": frameworks.list_frameworks(get_ctx(request), p)}


@router.post("/frameworks/builtin", status_code=201)
def activate_builtin(
    body: BuiltinFrameworkIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return frameworks.activate_builtin_framework(
        get_ctx(request),
        p,
        pack_key=body.pack_key,
        evidence_max_age_days=body.evidence_max_age_days,
    )


@router.post("/frameworks", status_code=201)
def create_custom(
    body: CustomFrameworkIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return frameworks.create_custom_framework(
        get_ctx(request),
        p,
        key=body.key,
        name=body.name,
        version=body.version,
        requirements=[r.model_dump() for r in body.requirements],
        evidence_max_age_days=body.evidence_max_age_days,
    )


@router.get("/frameworks/{framework_id}")
def get_framework(
    framework_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return frameworks.get_framework(get_ctx(request), p, framework_id)


@router.post("/frameworks/{framework_id}/retire")
def retire_framework(
    framework_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return frameworks.retire_framework(get_ctx(request), p, framework_id)


@router.get("/frameworks/{framework_id}/coverage")
def get_coverage(
    framework_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return frameworks.coverage(get_ctx(request), p, framework_id)


@router.post("/frameworks/{framework_id}/suggest-mappings")
def suggest(
    framework_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return frameworks.suggest_mappings(get_ctx(request), p, framework_id)


@router.get("/mappings")
def list_mappings(
    request: Request,
    p: Principal = Depends(get_principal),
    framework_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, pattern="^(suggested|approved|rejected)$"),
) -> dict[str, Any]:
    return {
        "items": frameworks.list_mappings(
            get_ctx(request), p, framework_id=framework_id, status=status
        )
    }


@router.post("/mappings", status_code=201)
def create_mapping(
    body: MappingIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return frameworks.create_mapping(
        get_ctx(request),
        p,
        control_id=body.control_id,
        requirement_id=body.requirement_id,
        rationale=body.rationale,
    )


@router.post("/mappings/{mapping_id}/decide")
def decide_mapping(
    mapping_id: uuid.UUID,
    body: MappingDecisionIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return frameworks.decide_mapping(
        get_ctx(request), p, mapping_id, decision=body.decision, reason=body.reason
    )
