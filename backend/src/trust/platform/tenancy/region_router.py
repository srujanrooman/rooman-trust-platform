"""Region and data residency HTTP API."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.auth import get_principal
from trust.platform.tenancy import region as region_service

router = APIRouter(prefix="/api/v1/tenancy/regions", tags=["regions"])


def _ctx(request: Request) -> PlatformContext:
            return request.app.state.ctx


# --- Schemas ---


class RegionCreateIn(BaseModel):
    region_code: str = Field(min_length=2, max_length=32)
    display_name: str = Field(min_length=1, max_length=200)
    provider: str = Field(min_length=1, max_length=64)
    endpoint_url: str | None = Field(default=None, max_length=500)
    is_enabled: bool = Field(default=True)


class RegionUpdateIn(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    provider: str | None = Field(default=None, min_length=1, max_length=64)
    endpoint_url: str | None = Field(default=None, max_length=500)
    is_enabled: bool | None = None


class RegionOut(BaseModel):
    id: str
    region_code: str
    display_name: str
    provider: str
    endpoint_url: str | None
    is_enabled: bool
    created_at: str
    updated_at: str


class RegionAssignIn(BaseModel):
    region_id: uuid.UUID


class RegionOutWithAssignment(BaseModel):
    tenant_id: str
    region_id: str | None
    region_code: str | None


# --- Region CRUD ---


@router.post("/", status_code=201)
def create_region(
    body: RegionCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> RegionOut:
    result = region_service.create_region(
        _ctx(request),
        p,
        region_code=body.region_code,
        display_name=body.display_name,
        provider=body.provider,
        endpoint_url=body.endpoint_url,
        is_enabled=body.is_enabled,
    )
    return RegionOut(**result)


@router.get("/")
def list_regions(
    request: Request,
    p: Principal = Depends(get_principal),
) -> list[RegionOut]:
    items = region_service.list_regions(_ctx(request), p)
    return [RegionOut(**i) for i in items]


@router.get("/{region_id}")
def get_region(
    region_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> RegionOut:
    result = region_service.get_region(_ctx(request), p, str(region_id))
    return RegionOut(**result)


@router.patch("/{region_id}")
def update_region(
    region_id: uuid.UUID,
    body: RegionUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> RegionOut:
    result = region_service.update_region(
        _ctx(request),
        p,
        str(region_id),
        display_name=body.display_name,
        provider=body.provider,
        endpoint_url=body.endpoint_url,
        is_enabled=body.is_enabled,
    )
    return RegionOut(**result)


@router.delete("/{region_id}")
def delete_region(
    region_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return region_service.delete_region(_ctx(request), p, str(region_id))


# --- Tenant region assignment ---


@router.get("/tenants/{tenant_id}/region")
def get_tenant_region(
    tenant_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> RegionOutWithAssignment:
    result = region_service.get_tenant_region(_ctx(request), p, str(tenant_id))
    if result is None:
        return RegionOutWithAssignment(
            tenant_id=str(tenant_id),
            region_id=None,
            region_code=None,
        )
    return RegionOutWithAssignment(
        tenant_id=str(tenant_id),
        region_id=result["id"],
        region_code=result["region_code"],
    )


@router.post("/tenants/{tenant_id}/region")
def assign_tenant_region(
    tenant_id: uuid.UUID,
    body: RegionAssignIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> RegionOutWithAssignment:
    result = region_service.assign_region(
        _ctx(request),
        p,
        str(tenant_id),
        str(body.region_id),
    )
    return RegionOutWithAssignment(
        tenant_id=str(tenant_id),
        region_id=result["region_id"],
        region_code=result["region_code"],
    )


# --- Residency check ---


@router.get("/tenants/{tenant_id}/residency/check")
def check_residency(
    tenant_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
    region_code: str = Query(..., min_length=1, max_length=32),
) -> dict[str, Any]:
    """Check whether accessing data in the given region is allowed for the tenant."""
    region_service.check_residency_allowed(_ctx(request), p, region_code)
    return {
        "tenant_id": str(tenant_id),
        "region_code": region_code,
        "allowed": True,
    }


@router.get("/tenants/{tenant_id}/region/current")
def get_current_region(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, str | None]:
    """Get the current tenant's assigned region code."""
    code = region_service.get_tenant_region_code(_ctx(request), p)
    return {"region_code": code}
