"""Bootstrap the initial compliance officer for a tenant.

Run with the OWNER database URL after a platform administrator has been provisioned:

    TRUST_MIGRATION_DATABASE_URL=... python scripts/bootstrap_compliance_officer.py \
        --tenant-slug acme \
        --user-email compliance@acme.example \
        --actor-email ops-admin@rooman.example \
        --justification "Initial compliance officer bootstrap for Acme tenant"

Enforces the same invariants as POST /api/v1/platform/tenants/{tenant_id}/compliance-officer/bootstrap:
- Actor must be an active, email-verified platform administrator (`is_platform_admin = true`).
- Target tenant must be active and must not already have an active compliance officer.
- Target user must be an active, email-verified, internal member of the target tenant.
- Records `platform.compliance_officer_bootstrapped` in both tenant and platform audit trails.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import create_engine, select
from trust.platform.audit.service import record_platform_event, record_tenant_event
from trust.platform.authorization.models import MembershipRole, Role
from trust.platform.identity.models import AppUser
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.db import tenant_session, unscoped_session


def bootstrap_compliance_officer_cli(
    database_url: str,
    *,
    tenant_slug: str,
    user_email: str,
    actor_email: str,
    justification: str,
) -> dict[str, str]:
    clean_j = justification.strip()
    if len(clean_j) < 10:
        raise ValueError("justification must be at least 10 characters")

    engine = create_engine(database_url)
    with unscoped_session(engine) as ps:
        actor = ps.execute(
            select(AppUser).where(AppUser.email == actor_email.strip().lower())
        ).scalar_one_or_none()
        if (
            actor is None
            or not actor.is_platform_admin
            or actor.status != "active"
            or not actor.email_verified
        ):
            raise PermissionError(
                "actor must be an active, email-verified platform administrator"
            )
        tenant = ps.execute(
            select(Tenant).where(Tenant.slug == tenant_slug.strip().lower())
        ).scalar_one_or_none()
        if tenant is None or tenant.status != "active":
            raise LookupError("active tenant not found")
        actor_id = actor.id
        tenant_id = tenant.id

    with tenant_session(tenant_id, engine, actor_id) as ts:
        role = ts.execute(
            select(Role).where(Role.tenant_id.is_(None), Role.key == "compliance_officer")
        ).scalar_one_or_none()
        if role is None:
            raise LookupError("compliance_officer system role not found")

        existing_co = ts.execute(
            select(MembershipRole)
            .join(Membership, Membership.id == MembershipRole.membership_id)
            .where(
                MembershipRole.tenant_id == tenant_id,
                MembershipRole.role_id == role.id,
                Membership.status == "active",
            )
        ).scalar_one_or_none()
        if existing_co is not None:
            raise RuntimeError("tenant already has an active compliance officer")

        target_user = ts.execute(
            select(AppUser).where(AppUser.email == user_email.strip().lower())
        ).scalar_one_or_none()
        if target_user is None or target_user.status != "active" or not target_user.email_verified:
            raise PermissionError("target user must be active and email-verified")

        member = ts.execute(
            select(Membership).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == target_user.id,
            )
        ).scalar_one_or_none()
        if member is None or member.status != "active" or member.user_kind != "internal":
            raise PermissionError("target membership must be an active internal member")

        ts.add(MembershipRole(membership_id=member.id, role_id=role.id, tenant_id=tenant_id))
        record_tenant_event(
            ts,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="platform.compliance_officer_bootstrapped",
            resource_kind="membership",
            resource_id=member.id,
            outcome="success",
            correlation_id="cli-bootstrap",
            metadata={
                "justification": clean_j,
                "user_id": str(target_user.id),
                "email": target_user.email,
                "via": "cli",
            },
        )
        membership_id = member.id
        target_user_id = target_user.id
        target_email = target_user.email

    with unscoped_session(engine) as ps:
        record_platform_event(
            ps,
            actor_id=actor_id,
            action="platform.compliance_officer_bootstrapped",
            outcome="success",
            correlation_id="cli-bootstrap",
            metadata={
                "tenant_id": str(tenant_id),
                "membership_id": str(membership_id),
                "user_id": str(target_user_id),
                "email": target_email,
                "justification": clean_j,
                "via": "cli",
            },
        )
    return {
        "tenant_id": str(tenant_id),
        "membership_id": str(membership_id),
        "user_id": str(target_user_id),
        "email": target_email,
    }


def main(argv: list[str] | None = None) -> int:
    import os

    parser = argparse.ArgumentParser(description="Bootstrap initial tenant compliance officer.")
    parser.add_argument("--tenant-slug", required=True)
    parser.add_argument("--user-email", required=True)
    parser.add_argument("--actor-email", required=True)
    parser.add_argument("--justification", required=True)
    args = parser.parse_args(argv)

    url = os.environ.get("TRUST_MIGRATION_DATABASE_URL", "")
    if not url:
        print("TRUST_MIGRATION_DATABASE_URL is required (owner role).", file=sys.stderr)
        return 2
    res = bootstrap_compliance_officer_cli(
        url,
        tenant_slug=args.tenant_slug,
        user_email=args.user_email,
        actor_email=args.actor_email,
        justification=args.justification,
    )
    print(f"compliance_officer bootstrapped: {res['email']} (tenant={res['tenant_id']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
