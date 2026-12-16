"""SAML 2.0 models (owned by `trust.platform.identity`)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.shared.db import Base

_TRUE = text("true")
_FALSE = text("false")


class SamlIdpConfig(Base):
    """SAML Identity Provider configuration for a tenant."""

    __tablename__ = "saml_idp_config"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_saml_idp_tenant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(500), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    sso_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    slo_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    x509_cert: Mapped[str] = mapped_column(Text(), nullable=False)
    attribute_map_json: Mapped[dict[str, str]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=_TRUE)
    auto_provision: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=_FALSE)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "tenant_id": str(self.tenant_id),
            "entity_id": self.entity_id,
            "name": self.name,
            "sso_url": self.sso_url,
            "slo_url": self.slo_url,
            "x509_cert": self.x509_cert,
            "attribute_map": self.attribute_map_json or {},
            "is_active": self.is_active,
            "auto_provision": self.auto_provision,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class SamlIdentity(Base):
    """Mapping between a SAML IdP subject and a Rooman Trust user."""

    __tablename__ = "saml_identity"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_saml_identity_tenant"),
        ForeignKeyConstraint(["user_id"], ["app_user.id"], name="fk_saml_identity_user"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    idp_entity_id: Mapped[str] = mapped_column(String(500), nullable=False)
    saml_subject: Mapped[str] = mapped_column(String(500), nullable=False)
    name_id: Mapped[str | None] = mapped_column(String(500), nullable=True)
    name_id_format: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    groups_json: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "tenant_id": str(self.tenant_id),
            "user_id": str(self.user_id),
            "idp_entity_id": self.idp_entity_id,
            "saml_subject": self.saml_subject,
            "name_id": self.name_id,
            "name_id_format": self.name_id_format,
            "email": self.email,
            "first_name": self.first_name,
            "last_name": self.last_name,
            "groups": self.groups_json or [],
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class SamlAuthnRequest(Base):
    """In-flight SAML authentication request (request ID -> IdP destination)."""

    __tablename__ = "saml_authn_request"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_saml_authn_tenant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    idp_entity_id: Mapped[str] = mapped_column(String(500), nullable=False)
    request_id: Mapped[str] = mapped_column(String(100), nullable=False)
    destination: Mapped[str] = mapped_column(String(1000), nullable=False)
    relay_state: Mapped[str | None] = mapped_column(String(500), nullable=True)
    issue_instant: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=_FALSE)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "tenant_id": str(self.tenant_id),
            "idp_entity_id": self.idp_entity_id,
            "request_id": self.request_id,
            "destination": self.destination,
            "relay_state": self.relay_state,
            "issue_instant": self.issue_instant.isoformat() if self.issue_instant else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "consumed": self.consumed,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
