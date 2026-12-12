"""Form builder, versioning, publishing, and archiving service (Step 16.4)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.forms._common import (
    DEFAULT_PAGE_LIMIT,
    InvalidTransition,
    audit_event,
    check_perm,
    emit_event,
    is_external,
    normalize_pagination,
    now_utc,
    scope_form,
)
from trust.modules.forms.catalogue import EXTERNAL_AUDIENCES, FORM_AUDIENCES, FORM_KEY_RE
from trust.modules.forms.models import Form, FormVersion
from trust.modules.forms.schema import validate_schema
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, NotFound, ValidationFailed


def _form_view(f: Form) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "key": f.key,
        "title": f.title,
        "description": f.description,
        "category": f.category,
        "audience": f.audience,
        "is_template": f.is_template,
        "status": f.status,
        "current_version_no": f.current_version_no,
        "current_version_id": str(f.current_version_id) if f.current_version_id else None,
        "public_enabled": f.public_enabled,
        "public_slug": f.public_slug,
        "embed_enabled": f.embed_enabled,
        "embed_allowed_origins": list(f.embed_allowed_origins or []),
        "owner_id": str(f.owner_id) if f.owner_id else str(f.created_by),
        "folder_id": str(f.folder_id) if f.folder_id else None,
        "settings": dict(f.settings or {}),
        "created_at": f.created_at.isoformat(),
        "updated_at": f.updated_at.isoformat(),
    }


def _version_view(v: FormVersion) -> dict[str, Any]:
    return {
        "id": str(v.id),
        "form_id": str(v.form_id),
        "version_no": v.version_no,
        "schema": v.schema,
        "immutable": v.immutable,
        "published_by": str(v.published_by) if v.published_by else None,
        "published_at": v.published_at.isoformat() if v.published_at else None,
        "created_at": v.created_at.isoformat(),
    }


def create_form(
    ctx: PlatformContext,
    p: Principal,
    *,
    key: str,
    title: str,
    schema: dict[str, Any],
    description: str | None = None,
    category: str = "general",
    audience: str = "internal",
    is_template: bool = False,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    clean_key = key.strip().lower()
    if not FORM_KEY_RE.match(clean_key):
        raise ValidationFailed(
            "form key must start with a lowercase letter and contain 2-80 [a-z0-9_-] chars"
        )
    if audience not in FORM_AUDIENCES:
        raise ValidationFailed(f"audience must be one of: {', '.join(sorted(FORM_AUDIENCES))}")
    norm_schema = validate_schema(schema)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        existing = s.execute(select(Form).where(Form.key == clean_key)).scalar_one_or_none()
        if existing is not None:
            raise Conflict("a form with this key already exists", code="FORM_KEY_EXISTS")

        f = Form(
            tenant_id=p.tenant_id,
            key=clean_key,
            title=title.strip(),
            description=description.strip() if description else None,
            category=category.strip().lower() or "general",
            audience=audience,
            is_template=is_template,
            status="draft",
            current_version_no=1,
            created_by=p.user_id,
        )
        s.add(f)
        s.flush()

        v1 = FormVersion(
            tenant_id=p.tenant_id,
            form_id=f.id,
            version_no=1,
            schema=norm_schema,
            immutable=False,
            created_by=p.user_id,
        )
        s.add(v1)
        s.flush()
        f.current_version_id = v1.id

        audit_event(s, p, "form.created", "form", f.id, {"key": f.key, "audience": f.audience})
        emit_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "form.created",
            {"form_id": str(f.id), "key": f.key},
        )
        out = _form_view(f)
        out["versions"] = [_version_view(v1)]
        return out


def list_forms(
    ctx: PlatformContext,
    p: Principal,
    *,
    status: str | None = None,
    category: str | None = None,
    is_template: bool | None = None,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    ext = is_external(p)
    check_perm(ctx, p, "form.submit" if ext else "form.read")
    limit, offset = normalize_pagination(limit, offset)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        q = select(Form).order_by(Form.created_at.desc(), Form.id.desc())
        if ext:
            q = q.where(Form.status == "published", Form.audience.in_(EXTERNAL_AUDIENCES))
        elif status:
            q = q.where(Form.status == status)
        if category:
            q = q.where(Form.category == category.strip().lower())
        if is_template is not None:
            q = q.where(Form.is_template == is_template)
        q = q.limit(limit).offset(offset)
        return [_form_view(f) for f in s.execute(q).scalars()]


def get_form(ctx: PlatformContext, p: Principal, form_id: uuid.UUID) -> dict[str, Any]:
    ext = is_external(p)
    check_perm(ctx, p, "form.submit" if ext else "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = scope_form(s, p, form_id)
        out = _form_view(f)
        if ext:
            cur = s.get(FormVersion, f.current_version_id) if f.current_version_id else None
            out["versions"] = [_version_view(cur)] if cur and cur.immutable else []
        else:
            versions = (
                s.execute(
                    select(FormVersion)
                    .where(FormVersion.form_id == f.id)
                    .order_by(FormVersion.version_no.desc())
                )
                .scalars()
                .all()
            )
            out["versions"] = [_version_view(v) for v in versions]
        return out


def update_form(
    ctx: PlatformContext,
    p: Principal,
    form_id: uuid.UUID,
    *,
    title: str | None = None,
    description: str | None = None,
    category: str | None = None,
    audience: str | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    if audience is not None and audience not in FORM_AUDIENCES:
        raise ValidationFailed(f"audience must be one of: {', '.join(sorted(FORM_AUDIENCES))}")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = scope_form(s, p, form_id)
        if f.status == "archived":
            raise InvalidTransition("archived forms cannot be edited")
        if title is not None:
            f.title = title.strip()
        if description is not None:
            f.description = description.strip() or None
        if category is not None:
            f.category = category.strip().lower() or "general"
        if audience is not None:
            f.audience = audience
        if settings is not None:
            if not isinstance(settings, dict):
                raise ValidationFailed("settings must be an object")
            merged = dict(f.settings or {})
            merged.update(settings)
            f.settings = merged
        f.updated_at = now_utc()
        audit_event(s, p, "form.updated", "form", f.id)
        return _form_view(f)


def save_draft_version(
    ctx: PlatformContext,
    p: Principal,
    form_id: uuid.UUID,
    *,
    schema: dict[str, Any],
) -> dict[str, Any]:
    """Update the current draft version, or create a new draft version if current is published."""
    check_perm(ctx, p, "form.build")
    norm_schema = validate_schema(schema)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = s.execute(select(Form).where(Form.id == form_id).with_for_update()).scalar_one_or_none()
        if f is None:
            raise NotFound("form not found")
        if f.status == "archived":
            raise InvalidTransition("archived forms cannot be edited")
        cur = s.get(FormVersion, f.current_version_id) if f.current_version_id else None
        if cur is not None and not cur.immutable:
            cur.schema = norm_schema
            f.updated_at = now_utc()
            audit_event(
                s, p, "form.version_updated", "form_version", cur.id, {"version_no": cur.version_no}
            )
            return _version_view(cur)

        next_no = f.current_version_no + 1
        new_ver = FormVersion(
            tenant_id=p.tenant_id,
            form_id=f.id,
            version_no=next_no,
            schema=norm_schema,
            immutable=False,
            created_by=p.user_id,
        )
        s.add(new_ver)
        s.flush()
        f.current_version_no = next_no
        f.current_version_id = new_ver.id
        f.updated_at = now_utc()
        audit_event(
            s, p, "form.version_created", "form_version", new_ver.id, {"version_no": next_no}
        )
        return _version_view(new_ver)


def create_new_version(
    ctx: PlatformContext,
    p: Principal,
    form_id: uuid.UUID,
    *,
    schema: dict[str, Any],
) -> dict[str, Any]:
    """Always create a fresh draft version (`version_no + 1`), never modifying prior versions."""
    check_perm(ctx, p, "form.build")
    norm_schema = validate_schema(schema)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = s.execute(select(Form).where(Form.id == form_id).with_for_update()).scalar_one_or_none()
        if f is None:
            raise NotFound("form not found")
        if f.status == "archived":
            raise InvalidTransition("archived forms cannot receive new versions")
        next_no = f.current_version_no + 1
        new_ver = FormVersion(
            tenant_id=p.tenant_id,
            form_id=f.id,
            version_no=next_no,
            schema=norm_schema,
            immutable=False,
            created_by=p.user_id,
        )
        s.add(new_ver)
        s.flush()
        f.current_version_no = next_no
        f.current_version_id = new_ver.id
        f.updated_at = now_utc()
        audit_event(
            s, p, "form.version_created", "form_version", new_ver.id, {"version_no": next_no}
        )
        return _version_view(new_ver)


def publish_form(
    ctx: PlatformContext,
    p: Principal,
    form_id: uuid.UUID,
    *,
    version_no: int | None = None,
) -> dict[str, Any]:
    """Validate and atomically publish a draft version, marking it immutable."""
    check_perm(ctx, p, "form.build")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = s.execute(select(Form).where(Form.id == form_id).with_for_update()).scalar_one_or_none()
        if f is None:
            raise NotFound("form not found")
        if f.status == "archived":
            raise InvalidTransition("archived forms cannot be published")
        if version_no is not None:
            ver = s.execute(
                select(FormVersion).where(
                    FormVersion.form_id == f.id, FormVersion.version_no == version_no
                )
            ).scalar_one_or_none()
        else:
            ver = s.get(FormVersion, f.current_version_id) if f.current_version_id else None
        if ver is None:
            raise NotFound("form version not found")
        if ver.immutable:
            raise Conflict(
                "this form version is already published",
                code="VERSION_ALREADY_PUBLISHED",
            )

        # Validate schema inside the publish transaction before freezing.
        ver.schema = validate_schema(ver.schema)
        now = now_utc()
        ver.immutable = True
        ver.published_by = p.user_id
        ver.published_at = now
        f.status = "published"
        f.current_version_id = ver.id
        f.current_version_no = ver.version_no
        f.updated_at = now

        audit_event(
            s,
            p,
            "form.published",
            "form",
            f.id,
            {"version_no": ver.version_no, "audience": f.audience},
        )
        emit_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "form.published",
            {
                "form_id": str(f.id),
                "form_version_id": str(ver.id),
                "version_no": ver.version_no,
                "audience": f.audience,
            },
        )
        out = _form_view(f)
        out["published_version"] = _version_view(ver)
        return out


def archive_form(ctx: PlatformContext, p: Principal, form_id: uuid.UUID) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = scope_form(s, p, form_id)
        if f.status == "archived":
            raise InvalidTransition("form is already archived")
        f.status = "archived"
        f.updated_at = now_utc()
        audit_event(s, p, "form.archived", "form", f.id)
        emit_event(s, p.tenant_id, p.correlation_id, "form.archived", {"form_id": str(f.id)})
        return _form_view(f)


def clone_from_template(
    ctx: PlatformContext,
    p: Principal,
    template_form_id: uuid.UUID,
    *,
    key: str,
    title: str,
    audience: str | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        tmpl = scope_form(s, p, template_form_id)
        if not tmpl.is_template:
            raise ValidationFailed("source form is not marked as a template")
        if tmpl.status == "archived":
            raise InvalidTransition("archived templates cannot be cloned")
        ver = s.get(FormVersion, tmpl.current_version_id) if tmpl.current_version_id else None
        if ver is None:
            raise NotFound("template version not found")
        schema_copy = dict(ver.schema)
        target_audience = audience or tmpl.audience
        category = tmpl.category

    return create_form(
        ctx,
        p,
        key=key,
        title=title,
        schema=schema_copy,
        category=category,
        audience=target_audience,
        is_template=False,
    )


def get_published_version_for_submission(
    s: Session, form_id: uuid.UUID, version_id: uuid.UUID
) -> FormVersion:
    """Return the exact published `FormVersion` for a submission, enforcing immutability."""
    ver = s.execute(
        select(FormVersion).where(FormVersion.id == version_id, FormVersion.form_id == form_id)
    ).scalar_one_or_none()
    if ver is None or not ver.immutable:
        raise ValidationFailed(
            "submission must reference an immutable published form version",
            code="FORM_VERSION_NOT_PUBLISHED",
        )
    return ver
