"""Identity use-cases: login, refresh rotation, logout, password reset, federation.

Transaction rule: anything that must persist even when the request is then rejected
(failed-login counters, reuse-detection revocation, audit of failures) is committed BEFORE the
error is raised; errors are raised after the `with` block exits.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from trust.platform.audit.service import record_platform_event, record_tenant_event
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.mailer import Email
from trust.platform.identity.models import (
    AppUser,
    AuthSession,
    EmailVerificationToken,
    ExternalIdentity,
    PasswordResetToken,
)
from trust.platform.identity.oidc import validate_id_token
from trust.platform.identity.passwords import (
    DUMMY_HASH,
    hash_password,
    needs_rehash,
    validate_password_policy,
    verify_password,
)
from trust.platform.identity.tokens import new_secret, sha256_hex
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.db import tenant_session, unscoped_session, user_session
from trust.shared.errors import Forbidden, InvalidCredentials, SessionInvalid, ValidationFailed


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class MembershipSummary:
    tenant_id: uuid.UUID
    tenant_name: str
    tenant_slug: str


@dataclass(frozen=True)
class IssuedSession:
    access_token: str
    expires_in: int
    refresh_cookie: str  # "<session_id>.<secret>"
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    memberships: list[MembershipSummary]


def normalize_email(email: str) -> str:
    return email.strip().lower()


def active_memberships(ctx: PlatformContext, user_id: uuid.UUID) -> list[MembershipSummary]:
    """Memberships of the user in ACTIVE tenants, via the self_select RLS policy."""
    with user_session(user_id, ctx.engine) as s:
        rows = s.execute(
            select(Tenant.id, Tenant.name, Tenant.slug)
            .join(Membership, Membership.tenant_id == Tenant.id)
            .where(
                Membership.user_id == user_id,
                Membership.status == "active",
                Tenant.status == "active",
            )
            .order_by(Membership.created_at)
        ).all()
    return [MembershipSummary(r[0], r[1], r[2]) for r in rows]


def create_session(
    s: Session, ctx: PlatformContext, user_id: uuid.UUID, tenant_id: uuid.UUID, method: str
) -> tuple[uuid.UUID, str]:
    st = ctx.settings
    now = _now()
    secret = new_secret()
    sess = AuthSession(
        user_id=user_id,
        tenant_id=tenant_id,
        refresh_hash=sha256_hex(secret),
        auth_method=method,
        idle_expires_at=now + timedelta(seconds=st.refresh_idle_ttl_seconds),
        absolute_expires_at=now + timedelta(seconds=st.refresh_absolute_ttl_seconds),
    )
    s.add(sess)
    s.flush()
    return sess.id, secret


def _issue(
    ctx: PlatformContext,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    session_id: uuid.UUID,
    secret: str,
    memberships: list[MembershipSummary],
) -> IssuedSession:
    return IssuedSession(
        access_token=ctx.tokens.issue(user_id, tenant_id, session_id),
        expires_in=ctx.settings.access_token_ttl_seconds,
        refresh_cookie=f"{session_id}.{secret}",
        tenant_id=tenant_id,
        user_id=user_id,
        memberships=memberships,
    )


def revoke_sessions(
    s: Session, user_id: uuid.UUID, reason: str, tenant_id: uuid.UUID | None = None
) -> None:
    stmt = update(AuthSession).where(
        AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)
    )
    if tenant_id is not None:
        stmt = stmt.where(AuthSession.tenant_id == tenant_id)
    s.execute(stmt.values(revoked_at=_now(), revoked_reason=reason))


def _start_session_for(
    ctx: PlatformContext,
    user_id: uuid.UUID,
    requested_tenant: uuid.UUID | None,
    method: str,
    correlation_id: str,
) -> IssuedSession:
    memberships = active_memberships(ctx, user_id)
    chosen = None
    if requested_tenant is not None:
        chosen = next((m for m in memberships if m.tenant_id == requested_tenant), None)
    elif memberships:
        chosen = memberships[0]
    if chosen is None:
        raise Forbidden("no active organization for this account", code="NO_ACTIVE_TENANT")
    with tenant_session(chosen.tenant_id, ctx.engine, user_id) as s:
        sid, secret = create_session(s, ctx, user_id, chosen.tenant_id, method)
        record_tenant_event(
            s,
            tenant_id=chosen.tenant_id,
            actor_id=user_id,
            action="auth.login",
            resource_kind="session",
            resource_id=sid,
            outcome="success",
            correlation_id=correlation_id,
            metadata={"method": method},
        )
    return _issue(ctx, user_id, chosen.tenant_id, sid, secret, memberships)


def login(
    ctx: PlatformContext,
    email: str,
    password: str,
    tenant_id: uuid.UUID | None,
    correlation_id: str,
    *,
    totp_code: str | None = None,
    recovery_code: str | None = None,
) -> IssuedSession:
    st = ctx.settings
    email = normalize_email(email)
    user_id: uuid.UUID | None = None
    verified_ok = False
    failure = "invalid"
    with unscoped_session(ctx.engine) as s:
        user = s.execute(select(AppUser).where(AppUser.email == email)).scalar_one_or_none()
        now = _now()
        if user is None or user.password_hash is None:
            verify_password(DUMMY_HASH, password)  # equalise timing; result ignored
            failure = "unknown_user"
        elif user.locked_until is not None and user.locked_until > now:
            verify_password(DUMMY_HASH, password)
            failure = "locked"
        elif not verify_password(user.password_hash, password):
            user.failed_login_count += 1
            if user.failed_login_count >= st.lockout_threshold:
                user.locked_until = now + timedelta(seconds=st.lockout_seconds)
                user.failed_login_count = 0
            failure = "bad_password"
        elif user.status != "active":
            failure = "disabled"
        else:
            if st.require_email_verification and not user.email_verified:
                failure = "email_unverified"
            else:
                user.failed_login_count = 0
                user.locked_until = None
                if needs_rehash(user.password_hash):
                    user.password_hash = hash_password(password)
                from trust.platform.identity import mfa

                mfa.verify_user_mfa_challenge(
                    s, ctx, user.id, totp_code=totp_code, recovery_code=recovery_code
                )
                user_id = user.id
                verified_ok = True
        if not verified_ok:
            record_platform_event(
                s,
                actor_id=user.id if user is not None else None,
                action="auth.login",
                outcome="failure",
                correlation_id=correlation_id,
                metadata={"reason": failure},
            )
    if not verified_ok or user_id is None:
        if failure == "email_unverified":
            raise Forbidden("email address is not verified", code="EMAIL_NOT_VERIFIED")
        # One message for unknown user / wrong password / locked / disabled (no enumeration).
        raise InvalidCredentials("email or password is incorrect")
    return _start_session_for(ctx, user_id, tenant_id, "password", correlation_id)


def federated_login(
    ctx: PlatformContext, id_token: str, tenant_id: uuid.UUID | None, correlation_id: str
) -> IssuedSession:
    claims = validate_id_token(id_token, ctx.issuers, ctx.jwks_provider)
    user_id: uuid.UUID | None = None
    with unscoped_session(ctx.engine) as s:
        link = s.execute(
            select(ExternalIdentity).where(
                ExternalIdentity.issuer == claims.issuer,
                ExternalIdentity.subject == claims.subject,
            )
        ).scalar_one_or_none()
        if link is not None:
            user = s.get(AppUser, link.user_id)
            if user is not None and user.status == "active":
                user_id = user.id
        record_platform_event(
            s,
            actor_id=user_id,
            action="auth.federated_login",
            outcome="success" if user_id else "failure",
            correlation_id=correlation_id,
            metadata={"issuer": claims.issuer},
        )
    if user_id is None:
        # Deliberately no automatic account creation or email-based linking.
        raise InvalidCredentials("external identity is not linked to an account")
    return _start_session_for(ctx, user_id, tenant_id, "oidc", correlation_id)


def refresh(ctx: PlatformContext, cookie: str, correlation_id: str) -> IssuedSession:
    try:
        sid_text, _, secret = cookie.partition(".")
        sid = uuid.UUID(sid_text)
    except ValueError as exc:
        raise SessionInvalid("refresh credential is invalid") from exc
    if not secret:
        raise SessionInvalid("refresh credential is invalid")
    presented = sha256_hex(secret)
    now = _now()
    outcome = "invalid"
    result: tuple[uuid.UUID, uuid.UUID, str] | None = None
    with unscoped_session(ctx.engine) as s:
        sess = s.execute(
            select(AuthSession).where(AuthSession.id == sid).with_for_update()
        ).scalar_one_or_none()
        if sess is None or sess.revoked_at is not None:
            outcome = "invalid"
        elif sess.previous_refresh_hash == presented:
            # An already-rotated secret was replayed: assume theft, kill the whole session.
            sess.revoked_at = now
            sess.revoked_reason = "refresh_reuse"
            record_platform_event(
                s,
                actor_id=sess.user_id,
                action="auth.refresh_reuse_detected",
                outcome="failure",
                correlation_id=correlation_id,
                metadata={"session_id": str(sess.id)},
            )
            outcome = "reuse"
        elif sess.refresh_hash != presented:
            outcome = "invalid"
        elif sess.idle_expires_at <= now or sess.absolute_expires_at <= now:
            sess.revoked_at = now
            sess.revoked_reason = "expired"
            outcome = "expired"
        else:
            user = s.get(AppUser, sess.user_id)
            tenant = s.get(Tenant, sess.tenant_id)
            if (
                user is None
                or user.status != "active"
                or tenant is None
                or (tenant.status != "active")
            ):
                outcome = "inactive"
            else:
                new = new_secret()
                sess.previous_refresh_hash = sess.refresh_hash
                sess.refresh_hash = sha256_hex(new)
                sess.last_used_at = now
                sess.idle_expires_at = min(
                    now + timedelta(seconds=ctx.settings.refresh_idle_ttl_seconds),
                    sess.absolute_expires_at,
                )
                result = (sess.user_id, sess.tenant_id, new)
                outcome = "ok"
    if outcome != "ok" or result is None:
        raise SessionInvalid("session is not valid")
    user_id, tenant_id, new_secret_value = result
    # The membership must still be active in this tenant.
    if not any(m.tenant_id == tenant_id for m in active_memberships(ctx, user_id)):
        raise SessionInvalid("session is not valid")
    return _issue(ctx, user_id, tenant_id, sid, new_secret_value, active_memberships(ctx, user_id))


def logout(ctx: PlatformContext, cookie: str | None, session_id: uuid.UUID | None) -> None:
    sid = session_id
    if sid is None and cookie:
        try:
            sid = uuid.UUID(cookie.partition(".")[0])
        except ValueError:
            return
    if sid is None:
        return
    with unscoped_session(ctx.engine) as s:
        s.execute(
            update(AuthSession)
            .where(AuthSession.id == sid, AuthSession.revoked_at.is_(None))
            .values(revoked_at=_now(), revoked_reason="logout")
        )


def switch_tenant(
    ctx: PlatformContext,
    user_id: uuid.UUID,
    current_session: uuid.UUID,
    target_tenant: uuid.UUID,
    correlation_id: str,
) -> IssuedSession:
    if not any(m.tenant_id == target_tenant for m in active_memberships(ctx, user_id)):
        raise Forbidden("not a member of that organization")
    with unscoped_session(ctx.engine) as s:
        s.execute(
            update(AuthSession)
            .where(AuthSession.id == current_session)
            .values(revoked_at=_now(), revoked_reason="switch_tenant")
        )
    return _start_session_for(ctx, user_id, target_tenant, "switch", correlation_id)


def request_password_reset(ctx: PlatformContext, email: str, correlation_id: str) -> None:
    """Always succeeds from the caller's view (no account enumeration)."""
    email = normalize_email(email)
    mail: Email | None = None
    with unscoped_session(ctx.engine) as s:
        user = s.execute(select(AppUser).where(AppUser.email == email)).scalar_one_or_none()
        if user is not None and user.status == "active":
            secret = new_secret()
            s.add(
                PasswordResetToken(
                    user_id=user.id,
                    token_hash=sha256_hex(secret),
                    expires_at=_now() + timedelta(seconds=ctx.settings.password_reset_ttl_seconds),
                )
            )
            link = f"{ctx.settings.app_base_url}/reset-password?token={secret}"
            mail = Email(email, "Reset your Rooman Trust password", f"Reset link: {link}")
        record_platform_event(
            s,
            actor_id=user.id if user else None,
            action="auth.password_reset_requested",
            outcome="success",
            correlation_id=correlation_id,
        )
    if mail is not None:
        ctx.mailer.send(mail)


def confirm_password_reset(
    ctx: PlatformContext, token: str, new_password: str, correlation_id: str
) -> None:
    ok = False
    with unscoped_session(ctx.engine) as s:
        row = s.execute(
            select(PasswordResetToken)
            .where(PasswordResetToken.token_hash == sha256_hex(token))
            .with_for_update()
        ).scalar_one_or_none()
        now = _now()
        if row is not None and row.used_at is None and row.expires_at > now:
            user = s.get(AppUser, row.user_id)
            if user is not None:
                try:
                    validate_password_policy(
                        new_password, user.email, ctx.settings.password_min_length
                    )
                except ValidationFailed:
                    raise
                user.password_hash = hash_password(new_password)
                user.failed_login_count = 0
                user.locked_until = None
                row.used_at = now
                revoke_sessions(s, user.id, "password_reset")
                record_platform_event(
                    s,
                    actor_id=user.id,
                    action="auth.password_reset_completed",
                    outcome="success",
                    correlation_id=correlation_id,
                )
                ok = True
    if not ok:
        raise ValidationFailed("reset token is invalid or expired", code="TOKEN_INVALID")


def send_verification_email(ctx: PlatformContext, s: Session, user: AppUser) -> None:
    secret = new_secret()
    s.add(
        EmailVerificationToken(
            user_id=user.id,
            token_hash=sha256_hex(secret),
            expires_at=_now() + timedelta(seconds=ctx.settings.email_verification_ttl_seconds),
        )
    )
    link = f"{ctx.settings.app_base_url}/verify-email?token={secret}"
    ctx.mailer.send(Email(user.email, "Verify your Rooman Trust email", f"Verify: {link}"))


def verify_email(ctx: PlatformContext, token: str) -> None:
    ok = False
    with unscoped_session(ctx.engine) as s:
        row = s.execute(
            select(EmailVerificationToken).where(
                EmailVerificationToken.token_hash == sha256_hex(token)
            )
        ).scalar_one_or_none()
        if row is not None and row.used_at is None and row.expires_at > _now():
            user = s.get(AppUser, row.user_id)
            if user is not None:
                user.email_verified = True
                row.used_at = _now()
                ok = True
    if not ok:
        raise ValidationFailed("verification token is invalid or expired", code="TOKEN_INVALID")


def send_verification_otp(ctx: PlatformContext, s: Session, user: AppUser) -> None:
    """Generate a 6-digit email verification OTP and deliver it via the configured mailer."""
    otp = f"{secrets.randbelow(1_000_000):06d}"
    s.add(
        EmailVerificationToken(
            user_id=user.id,
            token_hash=sha256_hex(f"{user.email}:{otp}"),
            expires_at=_now() + timedelta(minutes=10),
        )
    )
    ctx.mailer.send(
        Email(
            user.email,
            "Verify your Rooman Trust organization",
            f"Your Rooman Trust verification OTP is: {otp}\n\nThis code expires in 10 minutes.",
        )
    )


def verify_email_otp(ctx: PlatformContext, email: str, otp: str) -> None:
    """Verify a 6-digit email OTP for an unverified user account."""
    norm_email = normalize_email(email)
    clean_otp = otp.strip()
    ok = False
    with unscoped_session(ctx.engine) as s:
        user = s.execute(select(AppUser).where(AppUser.email == norm_email)).scalar_one_or_none()
        if user is not None:
            row = s.execute(
                select(EmailVerificationToken).where(
                    EmailVerificationToken.user_id == user.id,
                    EmailVerificationToken.token_hash == sha256_hex(f"{norm_email}:{clean_otp}"),
                    EmailVerificationToken.used_at.is_(None),
                )
            ).scalar_one_or_none()
            if row is not None and row.expires_at > _now():
                user.email_verified = True
                row.used_at = _now()
                ok = True
    if not ok:
        raise ValidationFailed("verification OTP is invalid or expired", code="OTP_INVALID")


def resend_verification_otp(ctx: PlatformContext, email: str) -> None:
    """Resend a 6-digit verification OTP if the user exists and is not yet verified."""
    norm_email = normalize_email(email)
    with unscoped_session(ctx.engine) as s:
        user = s.execute(select(AppUser).where(AppUser.email == norm_email)).scalar_one_or_none()
        if user is not None and not user.email_verified:
            send_verification_otp(ctx, s, user)


def change_password(
    ctx: PlatformContext,
    principal: Principal,
    *,
    current_password: str,
    new_password: str,
    revoke_other_sessions: bool = True,
    correlation_id: str,
) -> dict[str, Any]:
    """Verify current password, enforce password policy, re-hash, and optionally revoke other sessions."""
    revoked_count = 0
    now = _now()
    with unscoped_session(ctx.engine) as s:
        user = s.get(AppUser, principal.user_id)
        if user is None or user.password_hash is None:
            raise InvalidCredentials("current password cannot be verified")
        if not verify_password(user.password_hash, current_password):
            raise InvalidCredentials("current password is incorrect")
        if current_password == new_password:
            raise ValidationFailed("new password must differ from current password")
        validate_password_policy(new_password, user.email, ctx.settings.password_min_length)
        user.password_hash = hash_password(new_password)
        if revoke_other_sessions:
            others = (
                s.execute(
                    select(AuthSession).where(
                        AuthSession.user_id == principal.user_id,
                        AuthSession.id != principal.session_id,
                        AuthSession.revoked_at.is_(None),
                    )
                )
                .scalars()
                .all()
            )
            for sess in others:
                sess.revoked_at = now
                revoked_count += 1
        record_platform_event(
            s,
            actor_id=principal.user_id,
            action="auth.password.changed",
            outcome="success",
            correlation_id=correlation_id,
            metadata={"revoked_other_sessions": revoked_count},
        )
    from trust.platform.security_audit.service import emit_security_event

    emit_security_event(
        ctx,
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        actor_kind=principal.kind,
        category="auth",
        action="auth.password.changed",
        severity="medium",
        resource_kind="user",
        resource_id=str(principal.user_id),
        outcome="ok",
        correlation_id=correlation_id,
        metadata={"revoked_other_sessions": revoked_count},
    )
    return {"changed": True, "revoked_other_sessions": revoked_count}


def update_profile(
    ctx: PlatformContext,
    principal: Principal,
    *,
    display_name: str,
    correlation_id: str,
) -> dict[str, Any]:
    """Update authenticated user's display name."""
    clean_name = display_name.strip()
    if not clean_name or len(clean_name) > 120:
        raise ValidationFailed("display_name must be 1 to 120 characters")
    with unscoped_session(ctx.engine) as s:
        user = s.get(AppUser, principal.user_id)
        if user is None:
            raise ValidationFailed("user not found")
        user.display_name = clean_name
        record_platform_event(
            s,
            actor_id=principal.user_id,
            action="auth.profile.updated",
            outcome="success",
            correlation_id=correlation_id,
        )
        return {
            "id": str(user.id),
            "email": user.email,
            "display_name": user.display_name,
            "email_verified": user.email_verified,
        }
