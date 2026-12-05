"""Derived document extraction and PostgreSQL FTS chunk models (owned by `trust.modules.documents`)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.shared.db import Base


class DocumentExtraction(Base):
    __tablename__ = "document_extraction"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "source_module",
            "source_document_id",
            "source_sha256",
            name="uq_doc_extraction_source_hash",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_doc_extraction_id_tenant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    source_module: Mapped[str] = mapped_column(String(40))
    source_document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    source_sha256: Mapped[str] = mapped_column(String(64))
    engine: Mapped[str] = mapped_column(String(40))
    engine_version: Mapped[str] = mapped_column(String(40))
    page_count: Mapped[int] = mapped_column(Integer, server_default="1")
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentChunk(Base):
    __tablename__ = "document_chunk"
    __table_args__ = (
        ForeignKeyConstraint(
            ["extraction_id", "tenant_id"],
            ["document_extraction.id", "document_extraction.tenant_id"],
            name="fk_doc_chunk_extraction_tenant",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    extraction_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    ordinal: Mapped[int] = mapped_column(Integer)
    page_no: Mapped[int] = mapped_column(Integer, server_default="1")
    section_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    tsv: Mapped[str] = mapped_column(TSVECTOR)
