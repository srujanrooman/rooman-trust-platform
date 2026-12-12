from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from trust.platform.authorization.policy import Principal
from trust.platform.enterprise_identity import directory, groups, scim
from trust.platform.identity.auth import correlation_id_of, get_ctx, get_principal
from trust.shared.errors import DomainError, Unauthenticated

scim_router = APIRouter(prefix="/api/v1/scim/v2", tags=["scim"])
admin_router = APIRouter(prefix="/api/v1/enterprise-identity", tags=["enterprise-identity"])

SCIM_MEDIA_TYPE = "application/scim+json"
SCIM_ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"


def _scim_error(status_code: int, detail: str, scim_type: str | None = None) -> JSONResponse:
    body: dict[str, Any] = {
        "schemas": [SCIM_ERROR_SCHEMA],
        "status": str(status_code),
        "detail": detail,
    }
    if scim_type:
        body["scimType"] = scim_type
    return JSONResponse(status_code=status_code, content=body, media_type=SCIM_MEDIA_TYPE)


def _scim_auth(request: Request, required_scope: str) -> scim.ScimPrincipal:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise Unauthenticated("SCIM bearer token required")
    return scim.authenticate_scim_token(
        get_ctx(request), token, required_scope, correlation_id_of(request)
    )


def _scim_read(request: Request) -> scim.ScimPrincipal:
    return _scim_auth(request, "scim.read")


def _scim_write(request: Request) -> scim.ScimPrincipal:
    return _scim_auth(request, "scim.write")


def _run_scim(fn: Any, *args: Any, status_code: int = 200, **kwargs: Any) -> Response:
    try:
        data = fn(*args, **kwargs)
        if status_code == 204:
            return Response(status_code=204)
        return JSONResponse(status_code=status_code, content=data, media_type=SCIM_MEDIA_TYPE)
    except DomainError as exc:
        scim_type = "uniqueness" if exc.status == 409 else "invalidValue"
        return _scim_error(exc.status, exc.detail or str(exc), scim_type=scim_type)


# ------------------------------------------------------------------ SCIM 2.0 Endpoints


@scim_router.get("/ServiceProviderConfig")
def get_service_provider_config() -> JSONResponse:
    return JSONResponse(content=scim.scim_service_provider_config(), media_type=SCIM_MEDIA_TYPE)


@scim_router.get("/Schemas")
def get_schemas() -> JSONResponse:
    return JSONResponse(content=scim.scim_schemas(), media_type=SCIM_MEDIA_TYPE)


@scim_router.get("/ResourceTypes")
def get_resource_types() -> JSONResponse:
    return JSONResponse(content=scim.scim_resource_types(), media_type=SCIM_MEDIA_TYPE)


@scim_router.get("/Users")
def list_users(
    request: Request,
    filter: str | None = Query(default=None),
    startIndex: int = Query(default=1, ge=1),
    count: int = Query(default=50, ge=1, le=200),
) -> Response:
    try:
        sp = _scim_read(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(
        scim.scim_list_users,
        get_ctx(request),
        sp,
        filter_expr=filter,
        start_index=startIndex,
        count=count,
    )


@scim_router.post("/Users", status_code=status.HTTP_201_CREATED)
def create_user(request: Request, payload: dict[str, Any]) -> Response:
    try:
        sp = _scim_write(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_create_user, get_ctx(request), sp, payload, status_code=201)


@scim_router.get("/Users/{user_id}")
def get_user(request: Request, user_id: uuid.UUID) -> Response:
    try:
        sp = _scim_read(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_get_user, get_ctx(request), sp, user_id)


@scim_router.put("/Users/{user_id}")
def replace_user(request: Request, user_id: uuid.UUID, payload: dict[str, Any]) -> Response:
    try:
        sp = _scim_write(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_replace_user, get_ctx(request), sp, user_id, payload)


@scim_router.patch("/Users/{user_id}")
def patch_user(request: Request, user_id: uuid.UUID, payload: dict[str, Any]) -> Response:
    try:
        sp = _scim_write(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_patch_user, get_ctx(request), sp, user_id, payload)


@scim_router.delete("/Users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(request: Request, user_id: uuid.UUID) -> Response:
    try:
        sp = _scim_write(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_delete_user, get_ctx(request), sp, user_id, status_code=204)


@scim_router.get("/Groups")
def list_groups(
    request: Request,
    filter: str | None = Query(default=None),
    startIndex: int = Query(default=1, ge=1),
    count: int = Query(default=50, ge=1, le=200),
) -> Response:
    try:
        sp = _scim_read(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(
        scim.scim_list_groups,
        get_ctx(request),
        sp,
        filter_expr=filter,
        start_index=startIndex,
        count=count,
    )


@scim_router.post("/Groups", status_code=status.HTTP_201_CREATED)
def create_group(request: Request, payload: dict[str, Any]) -> Response:
    try:
        sp = _scim_write(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_create_group, get_ctx(request), sp, payload, status_code=201)


@scim_router.get("/Groups/{group_id}")
def get_group(request: Request, group_id: uuid.UUID) -> Response:
    try:
        sp = _scim_read(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_get_group, get_ctx(request), sp, group_id)


@scim_router.put("/Groups/{group_id}")
def replace_group(request: Request, group_id: uuid.UUID, payload: dict[str, Any]) -> Response:
    try:
        sp = _scim_write(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_replace_group, get_ctx(request), sp, group_id, payload)


@scim_router.patch("/Groups/{group_id}")
def patch_group(request: Request, group_id: uuid.UUID, payload: dict[str, Any]) -> Response:
    try:
        sp = _scim_write(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_patch_group, get_ctx(request), sp, group_id, payload)


@scim_router.delete("/Groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_group(request: Request, group_id: uuid.UUID) -> Response:
    try:
        sp = _scim_write(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_delete_group, get_ctx(request), sp, group_id, status_code=204)


@scim_router.post("/Bulk")
def bulk_operations(request: Request, payload: dict[str, Any]) -> Response:
    try:
        sp = _scim_write(request)
    except DomainError as exc:
        return _scim_error(exc.status, exc.detail or str(exc))
    return _run_scim(scim.scim_bulk, get_ctx(request), sp, payload)


# ------------------------------------------------------------------ Admin Endpoints


class ScimTokenCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: ["scim.read", "scim.write"])
    expires_in_days: int | None = Field(default=90, ge=1, le=3650)


class DirectoryCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    provider_type: str = Field(min_length=2, max_length=40)
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=636, ge=1, le=65535)
    use_tls: bool = True
    verify_tls_cert: bool = True
    ca_cert_pem: str | None = None
    bind_dn: str = Field(min_length=1, max_length=320)
    bind_password: SecretStr
    base_dn: str = Field(min_length=1, max_length=320)
    user_filter: str = "(objectClass=person)"
    group_filter: str = "(objectClass=groupOfNames)"
    group_role_mapping: dict[str, list[str]] = Field(default_factory=dict)
    conflict_resolution: str = "directory_wins"
    sync_interval_minutes: int | None = Field(default=60, ge=5, le=10080)


class DirectorySyncIn(BaseModel):
    suspend_missing: bool = False


class VaultGroupCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    role_keys: list[str] = Field(default_factory=list)
    policy: dict[str, Any] = Field(default_factory=dict)


class VaultGroupUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    role_keys: list[str] | None = None
    policy: dict[str, Any] | None = None


class GroupMemberIn(BaseModel):
    membership_id: uuid.UUID


class GroupShareIn(BaseModel):
    item_id: uuid.UUID
    access_level: str = "read_meta"


@admin_router.post("/scim-tokens", status_code=status.HTTP_201_CREATED)
def create_scim_token(
    request: Request,
    body: ScimTokenCreateIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return scim.create_scim_token(
        get_ctx(request),
        p,
        name=body.name,
        scopes=body.scopes,
        expires_in_days=body.expires_in_days,
    )


@admin_router.get("/scim-tokens")
def list_scim_tokens(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return scim.list_scim_tokens(get_ctx(request), p)


@admin_router.post("/scim-tokens/{token_id}/rotate")
def rotate_scim_token(
    request: Request,
    token_id: uuid.UUID,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return scim.rotate_scim_token(get_ctx(request), p, token_id)


@admin_router.delete("/scim-tokens/{token_id}")
def revoke_scim_token(
    request: Request,
    token_id: uuid.UUID,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return scim.revoke_scim_token(get_ctx(request), p, token_id)


@admin_router.get("/provisioned-users")
def list_provisioned_users(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return scim.list_provisioned_users(get_ctx(request), p)


@admin_router.post("/directories", status_code=status.HTTP_201_CREATED)
def create_directory(
    request: Request,
    body: DirectoryCreateIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return directory.create_directory_connection(
        get_ctx(request),
        p,
        name=body.name,
        provider_type=body.provider_type,
        host=body.host,
        port=body.port,
        use_tls=body.use_tls,
        verify_tls_cert=body.verify_tls_cert,
        ca_cert_pem=body.ca_cert_pem,
        bind_dn=body.bind_dn,
        bind_password=body.bind_password.get_secret_value(),
        base_dn=body.base_dn,
        user_filter=body.user_filter,
        group_filter=body.group_filter,
        group_role_mapping=body.group_role_mapping,
        conflict_resolution=body.conflict_resolution,
        sync_interval_minutes=body.sync_interval_minutes,
    )


@admin_router.get("/directories")
def list_directories(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return directory.list_directory_connections(get_ctx(request), p)


@admin_router.delete("/directories/{connection_id}")
def delete_directory(
    request: Request,
    connection_id: uuid.UUID,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return directory.delete_directory_connection(get_ctx(request), p, connection_id)


@admin_router.post("/directories/{connection_id}/sync")
def sync_directory(
    request: Request,
    connection_id: uuid.UUID,
    body: DirectorySyncIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return directory.sync_directory_connection(
        get_ctx(request),
        p,
        connection_id,
        suspend_missing=bool(body.suspend_missing) if body else False,
    )


@admin_router.get("/directories/{connection_id}/runs")
def list_directory_runs(
    request: Request,
    connection_id: uuid.UUID,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return directory.list_directory_sync_runs(get_ctx(request), p, connection_id)


@admin_router.post("/directories/run-due")
def run_due_directories(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return directory.run_due_directory_syncs(get_ctx(request), p)


@admin_router.get("/groups")
def list_groups_admin(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return groups.list_vault_groups(get_ctx(request), p)


@admin_router.post("/groups", status_code=status.HTTP_201_CREATED)
def create_group_admin(
    request: Request,
    body: VaultGroupCreateIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return groups.create_vault_group(
        get_ctx(request),
        p,
        name=body.name,
        description=body.description,
        role_keys=body.role_keys,
        policy=body.policy,
    )


@admin_router.patch("/groups/{group_id}")
def update_group_admin(
    request: Request,
    group_id: uuid.UUID,
    body: VaultGroupUpdateIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return groups.update_vault_group(
        get_ctx(request),
        p,
        group_id,
        name=body.name,
        description=body.description,
        role_keys=body.role_keys,
        policy=body.policy,
    )


@admin_router.delete("/groups/{group_id}")
def delete_group_admin(
    request: Request,
    group_id: uuid.UUID,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return groups.delete_vault_group(get_ctx(request), p, group_id)


@admin_router.post("/groups/{group_id}/members")
def add_group_member(
    request: Request,
    group_id: uuid.UUID,
    body: GroupMemberIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return groups.add_group_member(
        get_ctx(request), p, group_id, membership_id=body.membership_id
    )


@admin_router.delete("/groups/{group_id}/members/{membership_id}")
def remove_group_member(
    request: Request,
    group_id: uuid.UUID,
    membership_id: uuid.UUID,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return groups.remove_group_member(
        get_ctx(request), p, group_id, membership_id=membership_id
    )


@admin_router.post("/groups/{group_id}/shares")
def share_item_with_group(
    request: Request,
    group_id: uuid.UUID,
    body: GroupShareIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return groups.share_item_with_group(
        get_ctx(request),
        p,
        group_id,
        item_id=body.item_id,
        access_level=body.access_level,
    )


@admin_router.delete("/groups/{group_id}/shares/{item_id}")
def unshare_item_from_group(
    request: Request,
    group_id: uuid.UUID,
    item_id: uuid.UUID,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return groups.unshare_item_from_group(get_ctx(request), p, group_id, item_id=item_id)
