"""Tenant-scoped branded form portal and custom-domain verification administration."""

from __future__ import annotations

import re
import secrets
import shutil
import subprocess
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.forms._common import audit_event, check_perm, now_utc
from trust.modules.forms.models import Form, FormPortalConfig
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,78}[a-z0-9]$")
_DOMAIN_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _default_txt_resolver(domain: str) -> list[str]:
    """Query DNS TXT records for _rooman-verify.<domain> without fabricating verification."""
    record_host = f"_rooman-verify.{domain}"
    nslookup_bin = shutil.which("nslookup")
    if not nslookup_bin:
        return []
    try:
        proc = subprocess.run(  # noqa: S603
            [nslookup_bin, "-type=TXT", record_host],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        return [proc.stdout] if proc.stdout else []
    except Exception:  # noqa: BLE001
        return []


def _serialize_portal(cfg: FormPortalConfig) -> dict[str, Any]:
    return {
        "id": str(cfg.id),
        "tenant_id": str(cfg.tenant_id),
        "portal_slug": cfg.portal_slug,
        "brand_name": cfg.brand_name,
        "logo_url": cfg.logo_url,
        "primary_color": cfg.primary_color,
        "accent_color": cfg.accent_color,
        "custom_domain": cfg.custom_domain,
        "verification_token": cfg.verification_token,
        "verification_record_name": (
            f"_rooman-verify.{cfg.custom_domain}" if cfg.custom_domain else None
        ),
        "verification_record_value": f"rooman-verify={cfg.verification_token}",
        "dns_verified": cfg.dns_verified,
        "tls_status": cfg.tls_status,
        "verified_at": cfg.verified_at.isoformat() if cfg.verified_at else None,
        "published": cfg.published,
        "updated_at": cfg.updated_at.isoformat(),
    }


def get_portal_config(ctx: PlatformContext, p: Principal) -> dict[str, Any] | None:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        cfg = db.scalar(select(FormPortalConfig))
        return _serialize_portal(cfg) if cfg else None


def upsert_portal_config(
    ctx: PlatformContext,
    p: Principal,
    *,
    portal_slug: str,
    brand_name: str,
    logo_url: str | None = None,
    primary_color: str = "#2D7A3E",
    accent_color: str = "#1E3A5F",
    custom_domain: str | None = None,
    published: bool = False,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    slug = portal_slug.strip().lower()
    if not _SLUG_RE.match(slug):
        raise ValidationFailed("portal_slug must be 3-80 lowercase alphanumeric/hyphen characters")
    if not _HEX_COLOR_RE.match(primary_color) or not _HEX_COLOR_RE.match(accent_color):
        raise ValidationFailed("colors must be 6-digit hex codes like #2D7A3E")
    dom = custom_domain.strip().lower() if custom_domain else None
    if dom is not None and not _DOMAIN_RE.match(dom):
        raise ValidationFailed("invalid custom_domain hostname")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        cfg = db.scalar(select(FormPortalConfig))
        if cfg is None:
            cfg = FormPortalConfig(
                tenant_id=p.tenant_id,
                portal_slug=slug,
                brand_name=brand_name.strip()[:160],
                logo_url=logo_url.strip()[:512] if logo_url else None,
                primary_color=primary_color,
                accent_color=accent_color,
                custom_domain=dom,
                verification_token=secrets.token_hex(16),
                dns_verified=False,
                tls_status="pending_dns" if dom else "not_configured",
                published=published,
                updated_by=p.user_id,
            )
            db.add(cfg)
        else:
            domain_changed = dom != cfg.custom_domain
            cfg.portal_slug = slug
            cfg.brand_name = brand_name.strip()[:160]
            cfg.logo_url = logo_url.strip()[:512] if logo_url else None
            cfg.primary_color = primary_color
            cfg.accent_color = accent_color
            cfg.custom_domain = dom
            cfg.published = published
            cfg.updated_by = p.user_id
            cfg.updated_at = now_utc()
            if domain_changed:
                cfg.dns_verified = False
                cfg.verified_at = None
                cfg.verification_token = secrets.token_hex(16)
                cfg.tls_status = "pending_dns" if dom else "not_configured"
        db.flush()
        audit_event(
            db,
            p,
            "form.portal.updated",
            "form_portal_config",
            cfg.id,
            {
                "portal_slug": cfg.portal_slug,
                "custom_domain": cfg.custom_domain,
                "published": cfg.published,
            },
        )
        return _serialize_portal(cfg)


def verify_portal_domain(
    ctx: PlatformContext,
    p: Principal,
    *,
    txt_resolver: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    resolver = txt_resolver or _default_txt_resolver
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        cfg = db.scalar(select(FormPortalConfig))
        if cfg is None or not cfg.custom_domain:
            raise ValidationFailed("configure a custom_domain before running DNS verification")
        expected = f"rooman-verify={cfg.verification_token}"
        records = resolver(cfg.custom_domain)
        matched = any(expected in r for r in records)
        if matched:
            cfg.dns_verified = True
            cfg.verified_at = now_utc()
            # TLS certificate provisioning still requires reverse-proxy / ACME setup; never claim HTTPS active prematurely.
            cfg.tls_status = "dns_verified_tls_pending"
        else:
            cfg.dns_verified = False
            cfg.verified_at = None
            cfg.tls_status = "pending_dns"
        cfg.updated_at = now_utc()
        audit_event(
            db,
            p,
            "form.portal.domain_checked",
            "form_portal_config",
            cfg.id,
            {
                "custom_domain": cfg.custom_domain,
                "dns_verified": cfg.dns_verified,
                "tls_status": cfg.tls_status,
            },
        )
        db.flush()
        return _serialize_portal(cfg)


def get_public_portal(ctx: PlatformContext, portal_slug: str) -> dict[str, Any]:
    slug = portal_slug.strip().lower()
    with Session(ctx.engine) as db:
        cfg = db.scalar(
            select(FormPortalConfig).where(
                FormPortalConfig.portal_slug == slug, FormPortalConfig.published.is_(True)
            )
        )
        if cfg is None:
            raise NotFound("form portal not found")
        with tenant_session(cfg.tenant_id, ctx.engine, None) as tdb:
            forms = tdb.scalars(
                select(Form)
                .where(
                    Form.status == "published",
                    Form.audience.in_(("external", "both")),
                )
                .order_by(Form.updated_at.desc())
            ).all()
            return {
                "portal": {
                    "portal_slug": cfg.portal_slug,
                    "brand_name": cfg.brand_name,
                    "logo_url": cfg.logo_url,
                    "primary_color": cfg.primary_color,
                    "accent_color": cfg.accent_color,
                    "custom_domain": cfg.custom_domain if cfg.dns_verified else None,
                },
                "forms": [
                    {
                        "id": str(f.id),
                        "key": f.key,
                        "title": f.title,
                        "description": f.description,
                        "category": f.category,
                    }
                    for f in forms
                ],
            }
