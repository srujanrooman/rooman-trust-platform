"""Typed request bodies for the enterprise Contracts endpoints (P0-06).

Every bound matches or tightens an existing service-layer rule; nothing here invents a new product
rule. Unknown fields are ignored (pydantic default) so older clients keep working, and values are
validated in lax mode so ``"7"`` is still accepted where an integer is expected.
"""

from __future__ import annotations

import json
import uuid
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from trust.modules.contracts.catalogue import CONTRACT_TYPES

CollaboratorRole = Literal["owner", "editor", "reviewer", "fill_fields", "viewer"]
SharePermission = Literal["view", "comment", "redline"]
RedlineDecision = Literal["accept", "reject"]
Password = Annotated[str, Field(max_length=256)]


class DelegateApprovalIn(BaseModel):
    to_user_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=1000)


class TemplatePreviewIn(BaseModel):
    """``variables`` values may be any scalar; they are rendered as text (as before)."""

    variables: dict[
        Annotated[str, Field(min_length=1, max_length=100)], str | int | float | bool
    ] = Field(default_factory=dict, max_length=200)

    @field_validator("variables", mode="after")
    @classmethod
    def _stringify(cls, v: dict[str, Any]) -> dict[str, str]:
        out = {k: str(val) for k, val in v.items()}
        if any(len(val) > 20_000 for val in out.values()):
            raise ValueError("variable values must be at most 20000 characters")
        return out


class NotificationPreferencesIn(BaseModel):
    email_enabled: bool | None = None
    in_app_enabled: bool | None = None
    # The service clamps to 1..365 / 1..180; the schema only rejects absurd values.
    renewal_days_before: int | None = Field(default=None, ge=-3650, le=3650)
    obligation_days_before: int | None = Field(default=None, ge=-3650, le=3650)
    approval_reminders: bool | None = None


class AiDraftIn(BaseModel):
    contract_type: str = Field(default="msa", max_length=40)
    title: str = Field(default="", max_length=200)
    key_terms: str = Field(default="", max_length=4000)

    @field_validator("contract_type")
    @classmethod
    def _known_type(cls, v: str) -> str:
        if v not in CONTRACT_TYPES:
            raise ValueError(f"contract_type must be one of {sorted(CONTRACT_TYPES)}")
        return v


class AiSimplifyIn(BaseModel):
    text: str | None = Field(default=None, max_length=200_000)


class RetentionPurgeIn(BaseModel):
    older_than_days: int = Field(default=365, ge=1, le=36_500)
    dry_run: bool = True


class AutosaveIn(BaseModel):
    body_text: str = Field(default="", max_length=200_000)
    rich_html: str | None = Field(default=None, max_length=250_000)
    summary: str | None = Field(default=None, max_length=2000)
    expected_content_sha256: str | None = Field(
        default=None, min_length=64, max_length=64, pattern=r"^[0-9a-fA-F]{64}$"
    )


class CollaboratorIn(BaseModel):
    user_id: uuid.UUID
    role: CollaboratorRole = "reviewer"


class CustomFieldsIn(BaseModel):
    """``{"custom_fields": {...}}`` (current clients) or the legacy flat ``{...}`` body."""

    model_config = ConfigDict(extra="allow")
    custom_fields: dict[str, Any] | None = None

    def fields(self) -> dict[str, Any]:
        return dict(self.custom_fields) if self.custom_fields is not None else self._extras()

    def _extras(self) -> dict[str, Any]:
        return dict(self.model_extra or {})

    @field_validator("custom_fields", mode="after")
    @classmethod
    def _bounded(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        return v if v is None else _check_custom_fields(v)

    def model_post_init(self, __context: Any) -> None:
        if self.custom_fields is None and self.model_extra:
            _check_custom_fields(dict(self.model_extra))


def _check_custom_fields(v: dict[str, Any]) -> dict[str, Any]:
    if len(v) > 100:
        raise ValueError("at most 100 custom fields are allowed")
    if any((not isinstance(k, str)) or not 1 <= len(k) <= 100 for k in v):
        raise ValueError("custom field names must be 1-100 characters")
    try:
        size = len(json.dumps(v, default=str))
    except (TypeError, ValueError) as exc:
        raise ValueError("custom field values must be JSON-serializable") from exc
    if size > 50_000:
        raise ValueError("custom fields must be at most 50000 characters in total")
    return v


class RedlineIn(BaseModel):
    section_label: str = Field(default="Body", max_length=120)
    original_text: str = Field(default="", max_length=50_000)
    proposed_text: str = Field(min_length=1, max_length=50_000)
    rationale: str | None = Field(default=None, max_length=1000)


class ExternalRedlineIn(RedlineIn):
    password: Password | None = None


class RedlineDecisionIn(BaseModel):
    decision: RedlineDecision


class ShareLinkCreateIn(BaseModel):
    recipient_email: EmailStr
    recipient_name: str = Field(min_length=1, max_length=200)
    permission: SharePermission = "comment"
    expires_in_days: int = Field(default=7, ge=1, le=90)
    password: Password | None = None


class ShareAccessIn(BaseModel):
    password: Password | None = None


class ExternalCommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    password: Password | None = None


class ExtendContractIn(BaseModel):
    extension_days: int = Field(ge=1, le=3650)
    reason: str | None = Field(default=None, max_length=1000)


class LetterIn(BaseModel):
    reason: str = Field(default="", max_length=2000)


class WitnessAttestIn(BaseModel):
    witness_name: str = Field(min_length=1, max_length=200)
    witness_email: EmailStr
    statement: str = Field(min_length=1, max_length=4000)


class NegotiationRoundCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class NegotiationRoundCloseIn(BaseModel):
    summary: str | None = Field(default=None, max_length=2000)
