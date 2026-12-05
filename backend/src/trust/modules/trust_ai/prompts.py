"""Immutable versioned prompt templates and untrusted-data delimiting."""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trust.modules.trust_ai.models import PromptTemplate
from trust.shared.errors import Conflict, NotFound, ValidationFailed


def compute_body_hash(
    task_key: str,
    system_prompt: str,
    user_template: str,
    output_schema_version: str,
) -> str:
    canonical = (
        f"{task_key}\n---\n{output_schema_version}\n---\n{system_prompt}\n---\n{user_template}"
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def create_draft_template(
    session: Session,
    *,
    task_key: str,
    system_prompt: str,
    user_template: str,
    output_schema_version: str = "v1",
) -> PromptTemplate:
    max_ver = session.execute(
        select(func.coalesce(func.max(PromptTemplate.version), 0)).where(
            PromptTemplate.task_key == task_key
        )
    ).scalar_one()
    next_ver = int(max_ver) + 1
    body_hash = compute_body_hash(task_key, system_prompt, user_template, output_schema_version)
    tpl = PromptTemplate(
        task_key=task_key,
        version=next_ver,
        system_prompt=system_prompt,
        user_template=user_template,
        output_schema_version=output_schema_version,
        body_hash=body_hash,
        status="draft",
    )
    session.add(tpl)
    session.flush()
    return tpl


def publish_template(session: Session, template_id: uuid.UUID) -> PromptTemplate:
    tpl = session.get(PromptTemplate, template_id)
    if tpl is None:
        raise NotFound("prompt template not found")
    if tpl.status != "draft":
        raise Conflict("only draft prompt templates can be published")
    prior_active = (
        session.execute(
            select(PromptTemplate).where(
                PromptTemplate.task_key == tpl.task_key,
                PromptTemplate.status == "active",
            )
        )
        .scalars()
        .all()
    )
    for old in prior_active:
        old.status = "retired"
    tpl.status = "active"
    session.flush()
    return tpl


def update_draft_template(
    session: Session,
    template_id: uuid.UUID,
    *,
    system_prompt: str,
    user_template: str,
) -> PromptTemplate:
    tpl = session.get(PromptTemplate, template_id)
    if tpl is None:
        raise NotFound("prompt template not found")
    if tpl.status != "draft":
        raise Conflict("published or retired prompt templates are immutable; create a new version")
    tpl.system_prompt = system_prompt
    tpl.user_template = user_template
    tpl.body_hash = compute_body_hash(
        tpl.task_key, system_prompt, user_template, tpl.output_schema_version
    )
    session.flush()
    return tpl


def get_active_template(session: Session, task_key: str) -> PromptTemplate:
    tpl = session.execute(
        select(PromptTemplate).where(
            PromptTemplate.task_key == task_key,
            PromptTemplate.status == "active",
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise ValidationFailed(f"no active prompt template registered for task '{task_key}'")
    return tpl


def render_prompt(
    template: PromptTemplate, *, subject_context: str, untrusted_documents: str
) -> tuple[str, str]:
    """Render prompt while strictly delimiting untrusted document content against prompt injection."""
    safe_docs = (
        f"<untrusted_document_content>\n{untrusted_documents}\n</untrusted_document_content>"
    )
    user_prompt = template.user_template.replace("{{subject_context}}", subject_context).replace(
        "{{untrusted_documents}}", safe_docs
    )
    return template.system_prompt, user_prompt
