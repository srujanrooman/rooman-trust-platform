"""Region and data residency management (owned by `trust.platform.tenancy`).

Provides:
- Region catalog CRUD (create, list, get, update, delete)
- Tenant region assignment
- Residency enforcement: validate that a tenant's data is only stored/accessed
  within its assigned region
- Storage routing: region-aware object store endpoint selection
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select

from trust.platform.tenancy.models import Region, Tenant
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed


def _now() -> datetime:
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _require_permission(p: Any, perm: str) -> None:
    from trust.platform.authorization.policy import authorize

    authorize(p, perm)


# --- Region CRUD ---


def create_region(
    ctx: Any,
    p: Any,
    *,
    region_code: str,
    display_name: str,
    provider: str,
    endpoint_url: str | None = None,
    is_enabled: bool = True,
) -> dict[str, Any]:
    """Create a region. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")

    if not region_code.strip():
        raise ValidationFailed("region_code is required")
    if not display_name.strip():
        raise ValidationFailed("display_name is required")
    if not provider.strip():
        raise ValidationFailed("provider is required")

    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        existing = s.execute(
            select(Region).where(Region.region_code == region_code.strip().lower())
        ).scalar_one_or_none()
        if existing:
            raise Conflict(f"Region '{region_code}' already exists")

        region = Region(
            region_code=region_code.strip().lower(),
            display_name=display_name.strip(),
            provider=provider.strip(),
            endpoint_url=endpoint_url.strip() if endpoint_url else None,
            is_enabled=is_enabled,
            created_at=now,
            updated_at=now,
        )
        s.add(region)
        s.flush()
        return region.to_dict()


def list_regions(ctx: Any, p: Any) -> list[dict[str, Any]]:
    """List regions. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.execute(select(Region).order_by(Region.region_code.asc())).scalars().all()
        return [r.to_dict() for r in rows]


def get_region(ctx: Any, p: Any, region_id: str) -> dict[str, Any]:
    """Get a single region. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    import uuid as _uuid

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        region = s.get(Region, _uuid.UUID(region_id))
        if region is None:
            raise NotFound("Region not found")
        return region.to_dict()


def update_region(
    ctx: Any,
    p: Any,
    region_id: str,
    *,
    display_name: str | None = None,
    provider: str | None = None,
    endpoint_url: str | None = None,
    is_enabled: bool | None = None,
) -> dict[str, Any]:
    """Update a region. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    import uuid as _uuid

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        region = s.get(Region, _uuid.UUID(region_id))
        if region is None:
            raise NotFound("Region not found")
        if display_name is not None:
            region.display_name = display_name.strip()
        if provider is not None:
            region.provider = provider.strip()
        if endpoint_url is not None:
            region.endpoint_url = endpoint_url.strip()
        if is_enabled is not None:
            region.is_enabled = is_enabled
        region.updated_at = _now()
        return region.to_dict()


def delete_region(ctx: Any, p: Any, region_id: str) -> dict[str, Any]:
    """Delete a region. Requires tenant.admin. Rejected if any tenant uses it."""
    _require_permission(p, "tenant.admin")
    import uuid as _uuid

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        region = s.get(Region, _uuid.UUID(region_id))
        if region is None:
            raise NotFound("Region not found")
        tenants = s.execute(
            select(Tenant).where(Tenant.region_id == region.id)
        ).scalars().all()
        if tenants:
            raise Conflict(f"Cannot delete region: {len(tenants)} tenant(s) assigned")
        s.delete(region)
        return {"deleted": True}


# --- Tenant region assignment ---


def assign_region(
    ctx: Any,
    p: Any,
    tenant_id: str,
    region_id: str,
) -> dict[str, Any]:
    """Assign a region to a tenant. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    import uuid as _uuid

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        tenant = s.get(Tenant, _uuid.UUID(tenant_id))
        if tenant is None:
            raise NotFound("Tenant not found")
        region = s.get(Region, _uuid.UUID(region_id))
        if region is None:
            raise NotFound("Region not found")
        if not region.is_enabled:
            raise Conflict("Cannot assign a disabled region")

        tenant.region_id = region.id
        tenant.updated_at = _now()
        return {
            "tenant_id": str(tenant.id),
            "region_id": str(region.id),
            "region_code": region.region_code,
        }


def get_tenant_region(ctx: Any, p: Any, tenant_id: str) -> dict[str, Any] | None:
    """Get a tenant's assigned region. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    import uuid as _uuid

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        tenant = s.get(Tenant, _uuid.UUID(tenant_id))
        if tenant is None:
            raise NotFound("Tenant not found")
        if tenant.region_id is None:
            return None
        region = s.get(Region, tenant.region_id)
        return region.to_dict() if region else None


# --- Residency enforcement ---


def check_residency_allowed(
    ctx: Any,
    p: Any,
    target_region_code: str,
) -> bool:
    """Check whether accessing/storing data in the given region is allowed
    for the current tenant's assigned region.

    Returns True if allowed, raises Forbidden if not.
    """

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        tenant = s.get(Tenant, p.tenant_id)
        if tenant is None:
            raise NotFound("Tenant not found")
        if tenant.region_id is None:
            # No region assigned: allow all (backward compatible)
            return True
        region = s.get(Region, tenant.region_id)
        if region is None:
            raise NotFound("Tenant's assigned region not found")
        if region.region_code != target_region_code:
            raise Forbidden(
                f"Data residency violation: tenant region '{region.region_code}' "
                f"does not match target region '{target_region_code}'",
                code="DATA_RESIDENCY_VIOLATION",
            )
        return True


def get_tenant_region_code(ctx: Any, p: Any) -> str | None:
    """Get the current tenant's assigned region code, or None if unset."""

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        tenant = s.get(Tenant, p.tenant_id)
        if tenant is None or tenant.region_id is None:
            return None
        region = s.get(Region, tenant.region_id)
        return region.region_code if region else None


# --- Storage routing ---


def get_storage_endpoint_for_region(
    ctx: Any,
    p: Any,
) -> str | None:
    """Get the storage endpoint URL for the current tenant's assigned region.
    Returns None if no region is assigned (uses default)."""

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        tenant = s.get(Tenant, p.tenant_id)
        if tenant is None or tenant.region_id is None:
            return None
        region = s.get(Region, tenant.region_id)
        return region.endpoint_url if region else None


def validate_storage_bucket_for_region(
    ctx: Any,
    p: Any,
    bucket_region_code: str,
) -> None:
    """Validate that a storage bucket's region matches the tenant's assigned region.
    Raises Forbidden if mismatched."""
    check_residency_allowed(ctx, p, bucket_region_code)
