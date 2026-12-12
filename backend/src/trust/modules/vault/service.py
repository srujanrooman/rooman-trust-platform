"""Step 17.3: Vault item lifecycle, envelope encryption, rotation, and secure human-only reveal."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trust.modules.vault._common import (
    DEFAULT_PAGE_LIMIT,
    InvalidTransition,
    check_perm,
    emit_vault_event,
    normalize_pagination,
    now_utc,
    record_vault_audit,
)
from trust.modules.vault.crypto import (
    VaultKeyProvider,
    build_vault_key_provider,
    decrypt_secret,
    encrypt_secret,
)
from trust.modules.vault.models import (
    VAULT_ITEM_KINDS,
    VAULT_ITEM_STATUSES,
    VaultAccessLog,
    VaultGrant,
    VaultItem,
)
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.models import AppUser, AuthSession
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, SessionInvalid, ValidationFailed

MAX_TAGS = 20
MAX_TAG_LEN = 50
MIN_JUSTIFICATION_LEN = 5
MAX_JUSTIFICATION_LEN = 500
_UNSET = object()


def _normalize_tags(tags: list[str] | None) -> list[str]:
    if tags is None:
        return []
    if len(tags) > MAX_TAGS:
        raise ValidationFailed(f"tags cannot exceed {MAX_TAGS} entries")
    cleaned: list[str] = []
    seen: set[str] = set()
    for t in tags:
        s = t.strip()
        if not s:
            continue
        if len(s) > MAX_TAG_LEN:
            raise ValidationFailed(f"tag exceeds {MAX_TAG_LEN} characters")
        low = s.lower()
        if low not in seen:
            seen.add(low)
            cleaned.append(low)
    return cleaned


def _validate_justification(justification: str) -> str:
    j = justification.strip()
    if len(j) < MIN_JUSTIFICATION_LEN or len(j) > MAX_JUSTIFICATION_LEN:
        raise ValidationFailed(
            f"justification must be between {MIN_JUSTIFICATION_LEN} and {MAX_JUSTIFICATION_LEN} characters"
        )
    return j


def _get_item_or_404(s: Session, item_id: uuid.UUID, *, for_update: bool = False) -> VaultItem:
    stmt = select(VaultItem).where(VaultItem.id == item_id)
    if for_update:
        stmt = stmt.with_for_update()
    item = s.execute(stmt).scalar_one_or_none()
    if item is None:
        raise NotFound("vault item not found")
    return item


def create_item(
    ctx: PlatformContext,
    p: Principal,
    *,
    kind: str,
    name: str,
    secret_value: str,
    description: str | None = None,
    tags: list[str] | None = None,
    rotation_due_on: date | None = None,
    policy_id: uuid.UUID | None = None,
    key_provider: VaultKeyProvider | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "vault.item.create")
    if kind not in VAULT_ITEM_KINDS:
        raise ValidationFailed(f"invalid vault item kind '{kind}'")
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 200:
        raise ValidationFailed("name must be between 1 and 200 characters")
    clean_desc = description.strip() if description is not None else None
    if clean_desc is not None and len(clean_desc) > 1000:
        raise ValidationFailed("description cannot exceed 1000 characters")
    clean_tags = _normalize_tags(tags)

    provider = key_provider or build_vault_key_provider(ctx.settings)
    item_id = uuid.uuid4()
    plaintext_buf = bytearray(secret_value.encode("utf-8"))
    try:
        enc = encrypt_secret(
            provider,
            tenant_id=p.tenant_id,
            item_id=item_id,
            plaintext=bytes(plaintext_buf),
        )
    finally:
        for i in range(len(plaintext_buf)):
            plaintext_buf[i] = 0

    try:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            from trust.modules.vault.credentials import (
                enforce_policy_for_secret,
                record_item_version,
            )

            pol, secret_hmac, strength, breach = enforce_policy_for_secret(
                s,
                ctx.settings,
                p.tenant_id,
                secret_value=secret_value,
                policy_id=policy_id,
            )
            now = now_utc()
            item = VaultItem(
                id=item_id,
                tenant_id=p.tenant_id,
                kind=kind,
                name=clean_name,
                description=clean_desc,
                tags=clean_tags,
                enc_version=enc.enc_version,
                nonce=enc.nonce,
                ciphertext=enc.ciphertext,
                wrapped_dek=enc.wrapped_dek,
                key_ref=enc.key_ref,
                rotation_due_on=rotation_due_on,
                last_rotated_at=now,
                secret_hmac=secret_hmac,
                strength_score=strength["score"],
                is_weak=strength["is_weak"],
                is_breached=breach["breached"],
                breach_checked_at=now,
                policy_id=pol.id if pol else None,
                status="active",
                created_by=p.user_id,
            )
            s.add(item)
            s.flush()
            record_item_version(s, item, actor_id=p.user_id)
            record_vault_audit(
                s,
                p,
                item_id=item.id,
                access_action="created",
                audit_action="vault.item.created",
                meta={"kind": kind, "key_ref": enc.key_ref},
            )
            emit_vault_event(
                s,
                p.tenant_id,
                p.correlation_id,
                "vault.item.created",
                {"item_id": str(item.id), "kind": kind},
            )
            return item.metadata_dict()
    except IntegrityError as exc:
        raise Conflict("a vault item with this name already exists") from exc


def list_items(
    ctx: PlatformContext,
    p: Principal,
    *,
    kind: str | None = None,
    status: str | None = None,
    rotation_due_only: bool = False,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "vault.item.read_meta")
    limit, offset = normalize_pagination(limit, offset)
    if kind is not None and kind not in VAULT_ITEM_KINDS:
        raise ValidationFailed(f"invalid vault item kind '{kind}'")
    if status is not None and status not in VAULT_ITEM_STATUSES:
        raise ValidationFailed(f"invalid vault item status '{status}'")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(VaultItem).order_by(VaultItem.created_at.desc(), VaultItem.id.desc())
        if kind is not None:
            stmt = stmt.where(VaultItem.kind == kind)
        if status is not None:
            stmt = stmt.where(VaultItem.status == status)
        if rotation_due_only:
            stmt = stmt.where(
                VaultItem.status == "active",
                VaultItem.rotation_due_on.is_not(None),
                VaultItem.rotation_due_on <= now_utc().date(),
            )
        rows = s.execute(stmt.limit(limit).offset(offset)).scalars()
        return [row.metadata_dict() for row in rows]


def get_item(ctx: PlatformContext, p: Principal, item_id: uuid.UUID) -> dict[str, Any]:
    check_perm(ctx, p, "vault.item.read_meta")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        return _get_item_or_404(s, item_id).metadata_dict()


def update_item_metadata(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    name: str | None = None,
    description: str | None | object = _UNSET,
    tags: list[str] | None = None,
    rotation_due_on: date | None | object = _UNSET,
) -> dict[str, Any]:
    check_perm(ctx, p, "vault.item.update")
    try:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            item = _get_item_or_404(s, item_id, for_update=True)
            if item.status != "active":
                raise InvalidTransition(f"cannot update vault item in status '{item.status}'")
            if name is not None:
                clean_name = name.strip()
                if not clean_name or len(clean_name) > 200:
                    raise ValidationFailed("name must be between 1 and 200 characters")
                item.name = clean_name
            if description is not _UNSET:
                if description is None:
                    item.description = None
                elif isinstance(description, str):
                    clean_desc = description.strip()
                    if len(clean_desc) > 1000:
                        raise ValidationFailed("description cannot exceed 1000 characters")
                    item.description = clean_desc
            if tags is not None:
                item.tags = _normalize_tags(tags)
            if rotation_due_on is not _UNSET:
                item.rotation_due_on = (
                    rotation_due_on if isinstance(rotation_due_on, date) else None
                )
            item.updated_at = now_utc()
            s.flush()
            return item.metadata_dict()
    except IntegrityError as exc:
        raise Conflict("a vault item with this name already exists") from exc


def rotate_item_secret(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    secret_value: str,
    rotation_due_on: date | None | object = _UNSET,
    key_provider: VaultKeyProvider | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "vault.item.rotate")
    provider = key_provider or build_vault_key_provider(ctx.settings)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        item = _get_item_or_404(s, item_id, for_update=True)
        if item.status != "active":
            raise InvalidTransition(f"cannot rotate vault item in status '{item.status}'")

        from trust.modules.vault.credentials import enforce_policy_for_secret, record_item_version

        pol, secret_hmac, strength, breach = enforce_policy_for_secret(
            s,
            ctx.settings,
            p.tenant_id,
            secret_value=secret_value,
            policy_id=item.policy_id,
            exclude_item_id=item.id,
        )

        plaintext_buf = bytearray(secret_value.encode("utf-8"))
        try:
            enc = encrypt_secret(
                provider,
                tenant_id=p.tenant_id,
                item_id=item.id,
                plaintext=bytes(plaintext_buf),
            )
        finally:
            for i in range(len(plaintext_buf)):
                plaintext_buf[i] = 0

        now = now_utc()
        item.enc_version = enc.enc_version
        item.nonce = enc.nonce
        item.ciphertext = enc.ciphertext
        item.wrapped_dek = enc.wrapped_dek
        item.key_ref = enc.key_ref
        item.secret_hmac = secret_hmac
        item.strength_score = strength["score"]
        item.is_weak = strength["is_weak"]
        item.is_breached = breach["breached"]
        item.breach_checked_at = now
        if pol is not None:
            item.policy_id = pol.id
        item.last_rotated_at = now
        item.updated_at = now
        record_item_version(s, item, actor_id=p.user_id)
        if rotation_due_on is not _UNSET:
            item.rotation_due_on = rotation_due_on if isinstance(rotation_due_on, date) else None
        record_vault_audit(
            s,
            p,
            item_id=item.id,
            access_action="rotated",
            audit_action="vault.item.rotated",
            meta={"key_ref": enc.key_ref},
        )
        emit_vault_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "vault.item.rotated",
            {"item_id": str(item.id), "key_ref": enc.key_ref},
        )
        s.flush()
        return item.metadata_dict()


def archive_item(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    reason: str | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "vault.item.archive")
    clean_reason = reason.strip()[:500] if reason else None
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        item = _get_item_or_404(s, item_id, for_update=True)
        if item.status == "archived":
            raise InvalidTransition("vault item is already archived")
        item.status = "archived"
        item.updated_at = now_utc()
        record_vault_audit(
            s,
            p,
            item_id=item.id,
            access_action="archived",
            audit_action="vault.item.archived",
            justification=clean_reason,
        )
        emit_vault_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "vault.item.archived",
            {"item_id": str(item.id)},
        )
        from trust.platform.security_audit.service import record_security_event

        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="vault",
            action="vault.item.archived",
            severity="medium",
            resource_kind="vault_item",
            resource_id=str(item.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"name": item.name},
        )
        s.flush()
        return item.metadata_dict()


def reveal_item_secret(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    justification: str,
    totp_code: str | None = None,
    password: str | None = None,
    key_provider: VaultKeyProvider | None = None,
) -> dict[str, Any]:
    """Decrypt and return plaintext secret only for authorized human principals with active grant."""
    check_perm(ctx, p, "vault.item.reveal")
    clean_justification = _validate_justification(justification)
    provider = key_provider or build_vault_key_provider(ctx.settings)

    expired_grant_recorded = False
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        now = now_utc()
        # Revalidate active session, user, tenant, and internal membership immediately before decryption.
        sess = s.get(AuthSession, p.session_id)
        if (
            sess is None
            or sess.revoked_at is not None
            or sess.user_id != p.user_id
            or sess.tenant_id != p.tenant_id
            or sess.absolute_expires_at <= now
            or sess.idle_expires_at <= now
        ):
            raise SessionInvalid("session is not active")

        user = s.get(AppUser, p.user_id)
        tenant = s.get(Tenant, p.tenant_id)
        member = s.execute(
            select(Membership).where(
                Membership.tenant_id == p.tenant_id,
                Membership.user_id == p.user_id,
            )
        ).scalar_one_or_none()
        if (
            user is None
            or user.status != "active"
            or tenant is None
            or tenant.status != "active"
            or member is None
            or member.status != "active"
            or member.user_kind != "internal"
        ):
            raise Forbidden("active internal human membership required to reveal secrets")

        from trust.platform.identity.mfa import require_recent_step_up_in_session

        require_recent_step_up_in_session(
            s,
            ctx,
            p,
            sess,
            tenant_requires_step_up=False,
            totp_code=totp_code,
            password=password,
        )

        # Consistent lock ordering: VaultItem -> VaultGrant.
        item = _get_item_or_404(s, item_id, for_update=True)
        if item.status != "active":
            raise InvalidTransition(f"cannot reveal vault item in status '{item.status}'")

        grant = s.execute(
            select(VaultGrant)
            .where(
                VaultGrant.item_id == item.id,
                VaultGrant.principal_id == p.user_id,
                VaultGrant.status == "active",
                VaultGrant.revoked_at.is_(None),
            )
            .order_by(VaultGrant.expires_at.desc())
            .limit(1)
            .with_for_update()
        ).scalar_one_or_none()

        if grant is None:
            raise Forbidden("active vault reveal grant required")

        if grant.expires_at <= now:
            grant.status = "expired"
            record_vault_audit(
                s,
                p,
                item_id=item.id,
                access_action="grant_expired",
                audit_action="vault.grant.expired",
                meta={"grant_id": str(grant.id)},
            )
            expired_grant_recorded = True
        else:
            plaintext = decrypt_secret(
                provider,
                tenant_id=p.tenant_id,
                item_id=item.id,
                enc_version=item.enc_version,
                nonce=item.nonce,
                ciphertext=item.ciphertext,
                wrapped_dek=item.wrapped_dek,
                key_ref=item.key_ref,
            )
            record_vault_audit(
                s,
                p,
                item_id=item.id,
                access_action="reveal",
                audit_action="vault.item.revealed",
                justification=clean_justification,
                meta={"grant_id": str(grant.id)},
            )
            from trust.platform.security_audit.service import record_security_event

            record_security_event(
                s,
                ctx,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                actor_kind=p.kind,
                category="vault",
                action="vault.item.revealed",
                severity="info",
                resource_kind="vault_item",
                resource_id=str(item.id),
                outcome="ok",
                correlation_id=p.correlation_id,
                metadata={"grant_id": str(grant.id)},
            )
            item_name = item.name
            item_kind = item.kind
            secret_str = plaintext.decode("utf-8")
            grant_expires = grant.expires_at.isoformat()

    if expired_grant_recorded:
        raise Forbidden("vault reveal grant has expired")

    return {
        "id": str(item_id),
        "name": item_name,
        "kind": item_kind,
        "secret": secret_str,
        "grant_expires_at": grant_expires,
    }


def list_access_log(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "vault.item.read_meta")
    limit, offset = normalize_pagination(limit, offset)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _get_item_or_404(s, item_id)
        rows = s.execute(
            select(VaultAccessLog)
            .where(VaultAccessLog.item_id == item_id)
            .order_by(VaultAccessLog.occurred_at.desc(), VaultAccessLog.id.desc())
            .limit(limit)
            .offset(offset)
        ).scalars()
        return [
            {
                "id": str(r.id),
                "item_id": str(r.item_id),
                "actor_id": str(r.actor_id),
                "action": r.action,
                "justification": r.justification,
                "occurred_at": r.occurred_at.isoformat(),
            }
            for r in rows
        ]
