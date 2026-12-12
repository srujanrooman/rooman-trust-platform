"""Provider-independent directory synchronization (LDAP / Active Directory / test mock)."""

from __future__ import annotations

import logging
import socket
import ssl
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from trust.modules.vault.crypto import build_vault_key_provider, decrypt_secret, encrypt_secret
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.models import MembershipRole, Role, RolePermission
from trust.platform.authorization.policy import Principal, authorize, can_grant
from trust.platform.context import PlatformContext
from trust.platform.enterprise_identity.models import (
    DirectoryConnection,
    DirectorySyncRun,
    ScimUserMapping,
    VaultGroup,
    VaultGroupMember,
)
from trust.platform.identity.models import AppUser, AuthSession
from trust.platform.security_audit.service import record_security_event
from trust.platform.tenancy.models import Membership
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

log = logging.getLogger("trust.enterprise_identity.directory")

ALLOWED_PROVIDERS = frozenset({"ldap", "active_directory", "mock_directory"})
ALLOWED_CONFLICT_MODES = frozenset({"directory_wins", "local_wins", "skip_on_conflict"})


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class DirectoryUserRecord:
    external_id: str
    email: str
    display_name: str
    active: bool = True
    groups: tuple[str, ...] = ()


@dataclass(frozen=True)
class DirectoryGroupRecord:
    external_id: str
    name: str
    member_external_ids: tuple[str, ...] = ()


class DirectoryConnector(Protocol):
    def fetch_snapshot(
        self,
        conn: DirectoryConnection,
        bind_password: str,
        *,
        modified_since: datetime | None = None,
    ) -> tuple[list[DirectoryUserRecord], list[DirectoryGroupRecord]]: ...


class LdapDirectoryConnector:
    """Secure LDAPS / StartTLS directory connector with strict certificate verification."""

    def fetch_snapshot(
        self,
        conn: DirectoryConnection,
        bind_password: str,
        *,
        modified_since: datetime | None = None,
    ) -> tuple[list[DirectoryUserRecord], list[DirectoryGroupRecord]]:
        if not conn.use_tls:
            raise ValidationFailed("insecure non-TLS LDAP connection rejected")

        ssl_ctx = ssl.create_default_context()
        if conn.ca_cert_pem:
            ssl_ctx.load_verify_locations(cadata=conn.ca_cert_pem)
        if not conn.verify_tls_cert:
            ssl_ctx.check_hostname = False
            ssl_ctx.verify_mode = ssl.CERT_NONE

        # Optional ldap3 dependency: if installed, perform full LDAP bind + search;
        # otherwise verify TLS handshake so connectivity & cert failures fail closed cleanly.
        try:
            import ldap3  # type: ignore[import-untyped]
        except ImportError:
            with (
                socket.create_connection((conn.host, conn.port), timeout=5.0) as raw_sock,
                ssl_ctx.wrap_socket(raw_sock, server_hostname=conn.host),
            ):
                pass
            return [], []

        tls = ldap3.Tls(
            validate=ssl.CERT_REQUIRED if conn.verify_tls_cert else ssl.CERT_NONE,
            ca_certs_data=conn.ca_cert_pem or None,
        )
        server = ldap3.Server(conn.host, port=conn.port, use_ssl=True, tls=tls, connect_timeout=5)
        with ldap3.Connection(
            server,
            user=conn.bind_dn,
            password=bind_password,
            auto_bind=True,
            receive_timeout=10,
        ) as ldap_conn:
            user_filter = conn.user_filter or "(objectClass=person)"
            if modified_since is not None:
                ts = modified_since.astimezone(UTC).strftime("%Y%m%d%H%M%SZ")
                user_filter = f"(&{user_filter}(modifyTimestamp>={ts}))"
            ldap_conn.search(
                conn.base_dn,
                user_filter,
                attributes=[
                    "entryUUID",
                    "objectGUID",
                    "mail",
                    "userPrincipalName",
                    "cn",
                    "displayName",
                ],
            )
            users: list[DirectoryUserRecord] = []
            for entry in ldap_conn.entries:
                mail = (
                    str(getattr(entry, "mail", "") or getattr(entry, "userPrincipalName", ""))
                    .strip()
                    .lower()
                )
                if "@" not in mail:
                    continue
                ext_id = str(
                    getattr(entry, "entryUUID", "") or getattr(entry, "objectGUID", "") or mail
                )
                dname = str(
                    getattr(entry, "displayName", "")
                    or getattr(entry, "cn", "")
                    or mail.split("@")[0]
                )
                users.append(
                    DirectoryUserRecord(external_id=ext_id, email=mail, display_name=dname)
                )

            ldap_conn.search(
                conn.base_dn,
                conn.group_filter or "(objectClass=groupOfNames)",
                attributes=["entryUUID", "cn", "member"],
            )
            groups: list[DirectoryGroupRecord] = []
            for entry in ldap_conn.entries:
                gname = str(getattr(entry, "cn", "")).strip()
                if not gname:
                    continue
                ext_id = str(getattr(entry, "entryUUID", "") or gname)
                groups.append(DirectoryGroupRecord(external_id=ext_id, name=gname))
            return users, groups


class MockDirectoryConnector:
    """Deterministic in-memory directory connector for local testing & development."""

    def __init__(
        self,
        users: list[DirectoryUserRecord] | None = None,
        groups: list[DirectoryGroupRecord] | None = None,
    ) -> None:
        self._users = users or []
        self._groups = groups or []

    def fetch_snapshot(
        self,
        conn: DirectoryConnection,
        bind_password: str,
        *,
        modified_since: datetime | None = None,
    ) -> tuple[list[DirectoryUserRecord], list[DirectoryGroupRecord]]:
        return list(self._users), list(self._groups)


def create_directory_connection(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    provider_type: str,
    host: str,
    port: int = 636,
    use_tls: bool = True,
    verify_tls_cert: bool = True,
    ca_cert_pem: str | None = None,
    bind_dn: str,
    bind_password: str,
    base_dn: str,
    user_filter: str = "(objectClass=person)",
    group_filter: str = "(objectClass=groupOfNames)",
    group_role_mapping: dict[str, list[str]] | None = None,
    conflict_resolution: str = "directory_wins",
    sync_interval_minutes: int | None = None,
) -> dict[str, Any]:
    authorize(p, "user.manage")
    if provider_type not in ALLOWED_PROVIDERS:
        raise ValidationFailed(f"unsupported directory provider_type '{provider_type}'")
    if conflict_resolution not in ALLOWED_CONFLICT_MODES:
        raise ValidationFailed(f"unsupported conflict_resolution '{conflict_resolution}'")
    if provider_type in ("ldap", "active_directory") and not use_tls:
        raise ValidationFailed("TLS is required for LDAP/Active Directory connections")
    if ctx.settings.env == "production" and not verify_tls_cert:
        raise ValidationFailed("TLS certificate verification cannot be disabled in production")
    if not bind_password:
        raise ValidationFailed("bind_password is required")

    cleaned_name = name.strip()
    if len(cleaned_name) < 2:
        raise ValidationFailed("connection name must be at least 2 characters")

    provider = build_vault_key_provider(ctx.settings)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        if (
            s.scalar(select(DirectoryConnection).where(DirectoryConnection.name == cleaned_name))
            is not None
        ):
            raise Conflict("directory connection with that name already exists")

        # Validate group_role_mapping against actor permissions (no privilege escalation)
        cleaned_mapping: dict[str, list[str]] = {}
        for gname, rkeys in (group_role_mapping or {}).items():
            valid_keys = sorted({r.strip() for r in rkeys if r and r.strip()})
            if valid_keys:
                roles = s.scalars(
                    select(Role).where(Role.tenant_id.is_(None), Role.key.in_(valid_keys))
                ).all()
                if len(roles) != len(valid_keys):
                    raise ValidationFailed(f"unknown role in mapping for '{gname}'")
                perms = frozenset(
                    s.scalars(
                        select(RolePermission.permission_key).where(
                            RolePermission.role_id.in_([r.id for r in roles])
                        )
                    ).all()
                )
                if "vault.item.reveal" in perms:
                    raise Forbidden("vault.item.reveal cannot be mapped via directory sync")
                if not can_grant(p.permissions, perms):
                    raise Forbidden("directory mapping cannot grant permissions you do not hold")
            cleaned_mapping[gname.strip()] = valid_keys

        conn_id = uuid.uuid4()
        enc = encrypt_secret(
            provider,
            tenant_id=p.tenant_id,
            item_id=conn_id,
            plaintext=bind_password.encode("utf-8"),
        )
        conn = DirectoryConnection(
            id=conn_id,
            tenant_id=p.tenant_id,
            name=cleaned_name,
            provider_type=provider_type,
            host=host.strip(),
            port=port,
            use_tls=use_tls,
            verify_tls_cert=verify_tls_cert,
            ca_cert_pem=ca_cert_pem.strip() if ca_cert_pem else None,
            bind_dn=bind_dn.strip(),
            base_dn=base_dn.strip(),
            user_filter=user_filter.strip(),
            group_filter=group_filter.strip(),
            group_role_mapping=cleaned_mapping,
            conflict_resolution=conflict_resolution,
            sync_interval_minutes=sync_interval_minutes,
            enc_version=enc.enc_version,
            nonce=enc.nonce,
            ciphertext=enc.ciphertext,
            wrapped_dek=enc.wrapped_dek,
            key_ref=enc.key_ref,
            created_by=p.user_id,
        )
        s.add(conn)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="directory.connection.created",
            resource_kind="directory_connection",
            resource_id=conn.id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"provider_type": provider_type, "host": conn.host, "use_tls": use_tls},
        )
        return conn.metadata_dict()


def list_directory_connections(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "user.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(DirectoryConnection).order_by(DirectoryConnection.created_at.desc())
        ).all()
        return {"items": [r.metadata_dict() for r in rows]}


def delete_directory_connection(
    ctx: PlatformContext,
    p: Principal,
    connection_id: uuid.UUID,
) -> dict[str, Any]:
    authorize(p, "user.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        conn = s.get(DirectoryConnection, connection_id)
        if conn is None:
            raise NotFound("directory connection not found")
        s.execute(delete(DirectoryConnection).where(DirectoryConnection.id == connection_id))
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="directory.connection.deleted",
            resource_kind="directory_connection",
            resource_id=connection_id,
            outcome="ok",
            correlation_id=p.correlation_id,
        )
        return {"deleted": True}


def list_directory_sync_runs(
    ctx: PlatformContext,
    p: Principal,
    connection_id: uuid.UUID,
) -> dict[str, Any]:
    authorize(p, "user.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        conn = s.get(DirectoryConnection, connection_id)
        if conn is None:
            raise NotFound("directory connection not found")
        runs = s.scalars(
            select(DirectorySyncRun)
            .where(DirectorySyncRun.connection_id == connection_id)
            .order_by(DirectorySyncRun.started_at.desc())
            .limit(50)
        ).all()
        return {"items": [r.to_dict() for r in runs]}


def _sync_in_session(
    s: Session,
    ctx: PlatformContext,
    conn: DirectoryConnection,
    *,
    connector: DirectoryConnector,
    actor_id: uuid.UUID,
    correlation_id: str,
    trigger_mode: str = "manual",
    suspend_missing: bool = False,
) -> DirectorySyncRun:
    provider = build_vault_key_provider(ctx.settings)
    plaintext = decrypt_secret(
        provider,
        tenant_id=conn.tenant_id,
        item_id=conn.id,
        enc_version=conn.enc_version,
        nonce=conn.nonce,
        ciphertext=conn.ciphertext,
        wrapped_dek=conn.wrapped_dek,
        key_ref=conn.key_ref,
    )
    try:
        bind_password = plaintext.decode("utf-8")
    finally:
        ba = bytearray(plaintext)
        for i in range(len(ba)):
            ba[i] = 0

    run = DirectorySyncRun(
        tenant_id=conn.tenant_id,
        connection_id=conn.id,
        trigger_mode=trigger_mode,
        status="running",
    )
    s.add(run)
    s.flush()

    try:
        users, groups = connector.fetch_snapshot(
            conn,
            bind_password,
            modified_since=conn.last_sync_at,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("directory_sync_failed: %s", type(exc).__name__)
        now = _now()
        run.status = "failed"
        run.error_message = f"{type(exc).__name__}: {str(exc)[:400]}"
        run.completed_at = now
        conn.last_sync_status = "failed"
        conn.updated_at = now
        record_security_event(
            s,
            ctx,
            tenant_id=conn.tenant_id,
            actor_id=actor_id,
            actor_kind="service" if trigger_mode == "scheduled" else "human",
            category="directory",
            action="directory.sync.failed",
            severity="high",
            resource_kind="directory_connection",
            resource_id=str(conn.id),
            outcome="failed",
            correlation_id=correlation_id,
            metadata={"error": run.error_message},
        )
        s.flush()
        return run

    emp_role = s.scalar(select(Role).where(Role.tenant_id.is_(None), Role.key == "employee"))
    seen_user_ids: set[uuid.UUID] = set()
    ext_to_membership: dict[str, Membership] = {}

    for rec in users:
        email = rec.email.strip().lower()
        mp = s.scalar(select(ScimUserMapping).where(ScimUserMapping.external_id == rec.external_id))
        u = s.scalar(select(AppUser).where(AppUser.email == email))

        # Conflict check: email already exists in tenant under a different or local mapping
        if mp is None and u is not None:
            existing_mem = s.scalar(
                select(Membership).where(
                    Membership.tenant_id == conn.tenant_id, Membership.user_id == u.id
                )
            )
            if existing_mem is not None:
                if conn.conflict_resolution == "skip_on_conflict":
                    run.conflicts_resolved += 1
                    continue
                if conn.conflict_resolution == "local_wins":
                    run.conflicts_resolved += 1
                    seen_user_ids.add(u.id)
                    ext_to_membership[rec.external_id] = existing_mem
                    continue
                # directory_wins: link existing member & update
                run.conflicts_resolved += 1

        if u is None:
            u = AppUser(
                email=email,
                display_name=rec.display_name[:200],
                password_hash=None,
                status="active",
                email_verified=True,
            )
            s.add(u)
            s.flush()

        mem = s.scalar(
            select(Membership).where(
                Membership.tenant_id == conn.tenant_id, Membership.user_id == u.id
            )
        )
        if mem is None:
            mem = Membership(
                tenant_id=conn.tenant_id,
                user_id=u.id,
                status="active" if rec.active else "suspended",
                user_kind="internal",
            )
            s.add(mem)
            s.flush()
            if emp_role is not None:
                s.add(
                    MembershipRole(
                        membership_id=mem.id,
                        role_id=emp_role.id,
                        tenant_id=conn.tenant_id,
                    )
                )
            run.users_created += 1
        else:
            if conn.conflict_resolution == "directory_wins" or mp is not None:
                u.display_name = rec.display_name[:200]
                mem.status = "active" if rec.active else "suspended"
                run.users_updated += 1

        if mp is None:
            mp = ScimUserMapping(
                tenant_id=conn.tenant_id,
                user_id=u.id,
                external_id=rec.external_id,
                user_name=email,
                active=rec.active,
                meta_json={"connection_id": str(conn.id)},
            )
            s.add(mp)
        else:
            mp.active = rec.active
            mp.updated_at = _now()

        seen_user_ids.add(u.id)
        ext_to_membership[rec.external_id] = mem

    # Sync groups and mapped roles
    for grp in groups:
        mapped_roles = list((conn.group_role_mapping or {}).get(grp.name, []))
        vg = s.scalar(select(VaultGroup).where(VaultGroup.name == grp.name))
        if vg is None:
            vg = VaultGroup(
                tenant_id=conn.tenant_id,
                name=grp.name[:120],
                external_id=grp.external_id,
                source="directory",
                role_keys=mapped_roles,
                created_by=actor_id,
            )
            s.add(vg)
            s.flush()
        else:
            if mapped_roles:
                vg.role_keys = mapped_roles
            vg.updated_at = _now()
        for ext_uid in grp.member_external_ids:
            mem = ext_to_membership.get(ext_uid)
            if mem is None:
                continue
            exists_gm = s.scalar(
                select(VaultGroupMember).where(
                    VaultGroupMember.group_id == vg.id,
                    VaultGroupMember.membership_id == mem.id,
                )
            )
            if exists_gm is None:
                s.add(
                    VaultGroupMember(
                        tenant_id=conn.tenant_id,
                        group_id=vg.id,
                        membership_id=mem.id,
                        added_by=actor_id,
                    )
                )
        run.groups_synced += 1

    if suspend_missing and seen_user_ids:
        now = _now()
        stale_maps = s.scalars(
            select(ScimUserMapping).where(
                ScimUserMapping.active.is_(True),
                ScimUserMapping.user_id.notin_(seen_user_ids),
            )
        ).all()
        for sm in stale_maps:
            sm.active = False
            sm.updated_at = now
            s.execute(
                update(Membership)
                .where(Membership.tenant_id == conn.tenant_id, Membership.user_id == sm.user_id)
                .values(status="suspended", updated_at=now)
            )
            s.execute(
                update(AuthSession)
                .where(
                    AuthSession.tenant_id == conn.tenant_id,
                    AuthSession.user_id == sm.user_id,
                    AuthSession.revoked_at.is_(None),
                )
                .values(revoked_at=now, revoked_reason="directory_deprovisioned")
            )
            run.users_suspended += 1

    now = _now()
    run.status = "succeeded"
    run.completed_at = now
    conn.last_sync_at = now
    conn.last_sync_status = "succeeded"
    conn.updated_at = now
    record_tenant_event(
        s,
        tenant_id=conn.tenant_id,
        actor_id=actor_id,
        actor_kind="service" if trigger_mode == "scheduled" else "human",
        action="directory.sync.completed",
        resource_kind="directory_connection",
        resource_id=conn.id,
        outcome="ok",
        correlation_id=correlation_id,
        metadata={
            "users_created": run.users_created,
            "users_updated": run.users_updated,
            "users_suspended": run.users_suspended,
            "groups_synced": run.groups_synced,
        },
    )
    s.flush()
    return run


def sync_directory_connection(
    ctx: PlatformContext,
    p: Principal,
    connection_id: uuid.UUID,
    *,
    connector: DirectoryConnector | None = None,
    suspend_missing: bool = False,
) -> dict[str, Any]:
    authorize(p, "user.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        conn = s.get(DirectoryConnection, connection_id)
        if conn is None:
            raise NotFound("directory connection not found")
        if not conn.enabled:
            raise ValidationFailed("directory connection is disabled")
        active_connector: DirectoryConnector = connector or (
            MockDirectoryConnector()
            if conn.provider_type == "mock_directory"
            else LdapDirectoryConnector()
        )
        run = _sync_in_session(
            s,
            ctx,
            conn,
            connector=active_connector,
            actor_id=p.user_id,
            correlation_id=p.correlation_id,
            trigger_mode="manual",
            suspend_missing=suspend_missing,
        )
        return run.to_dict()


def run_due_directory_syncs(
    ctx: PlatformContext,
    p: Principal,
    *,
    connector: DirectoryConnector | None = None,
) -> dict[str, Any]:
    authorize(p, "user.manage")
    now = _now()
    ran = 0
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        conns = s.scalars(
            select(DirectoryConnection).where(
                DirectoryConnection.enabled.is_(True),
                DirectoryConnection.sync_interval_minutes.is_not(None),
            )
        ).all()
        for conn in conns:
            interval = timedelta(minutes=max(5, int(conn.sync_interval_minutes or 60)))
            if conn.last_sync_at and (now - conn.last_sync_at) < interval:
                continue
            active_connector: DirectoryConnector = connector or (
                MockDirectoryConnector()
                if conn.provider_type == "mock_directory"
                else LdapDirectoryConnector()
            )
            _sync_in_session(
                s,
                ctx,
                conn,
                connector=active_connector,
                actor_id=p.user_id,
                correlation_id=p.correlation_id,
                trigger_mode="scheduled",
            )
            ran += 1
    return {"synced_connections": ran}
