"""trust_ai and documents: prompt templates, ai jobs/results/reviews/quotas/usage, and derived document extraction/FTS chunks

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TENANT_TABLES = (
    "ai_job",
    "ai_result",
    "ai_review",
    "ai_quota_counter",
    "ai_usage_ledger",
    "document_extraction",
    "document_chunk",
)

PROMPT_STATUSES = "('draft','active','retired')"
AI_JOB_STATUSES = "('queued','running','succeeded','needs_review','rejected_invalid','failed','cancelled','expired')"
VALIDATION_STATUSES = "('valid','repaired','invalid')"
HUMAN_REVIEW_STATUSES = "('pending','accepted','edited','rejected','not_required')"
APPLY_STATUSES = "('not_applicable','pending','applied','apply_failed')"
REVIEW_DECISIONS = "('accepted','edited','rejected')"


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id",
        pg.UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "tenant_id",
        pg.UUID(as_uuid=True),
        sa.ForeignKey("tenant.id"),
        nullable=False,
    )


def _ts(name: str, *, nullable: bool = False, server_default: object = None) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=server_default,  # type: ignore[arg-type]
    )


def upgrade() -> None:
    # 1. Global immutable prompt_template (non-RLS)
    op.create_table(
        "prompt_template",
        _pk(),
        sa.Column("task_key", sa.String(80), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("system_prompt", sa.Text, nullable=False),
        sa.Column("user_template", sa.Text, nullable=False),
        sa.Column("output_schema_version", sa.String(40), nullable=False),
        sa.Column("body_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("task_key", "version", name="uq_prompt_template_task_version"),
        sa.CheckConstraint(f"status in {PROMPT_STATUSES}", name="ck_prompt_template_status"),
    )
    op.execute(
        """
        CREATE FUNCTION prevent_published_prompt_mutation() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('active', 'retired') THEN
                    RAISE EXCEPTION 'published prompt_template cannot be deleted';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.status = 'active' THEN
                IF NEW.status = 'retired'
                   AND NEW.task_key = OLD.task_key
                   AND NEW.version = OLD.version
                   AND NEW.system_prompt = OLD.system_prompt
                   AND NEW.user_template = OLD.user_template
                   AND NEW.output_schema_version = OLD.output_schema_version
                   AND NEW.body_hash = OLD.body_hash THEN
                    RETURN NEW;
                END IF;
                RAISE EXCEPTION 'active prompt_template content is immutable';
            END IF;
            IF OLD.status = 'retired' THEN
                RAISE EXCEPTION 'retired prompt_template is immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER trg_prompt_template_immutable
            BEFORE UPDATE OR DELETE ON prompt_template
            FOR EACH ROW EXECUTE FUNCTION prevent_published_prompt_mutation();
        """
    )

    # 2. ai_job
    op.create_table(
        "ai_job",
        _pk(),
        _tenant(),
        sa.Column("task_key", sa.String(80), nullable=False),
        sa.Column("task_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column(
            "prompt_template_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("prompt_template.id"),
            nullable=True,
        ),
        sa.Column("prompt_body_hash", sa.String(64), nullable=True),
        sa.Column("subject_module", sa.String(40), nullable=False),
        sa.Column("subject_kind", sa.String(40), nullable=False),
        sa.Column("subject_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "source_document_ids", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("requested_by", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("requested_by_kind", sa.String(20), nullable=False, server_default="human"),
        sa.Column(
            "requested_by_user_kind", sa.String(20), nullable=False, server_default="internal"
        ),
        sa.Column("requested_by_vendor_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("routing_policy", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="queued"),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("locked_by", sa.String(120), nullable=True),
        _ts("lease_expires_at", nullable=True),
        sa.Column("attempt_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(80), nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("started_at", nullable=True),
        _ts("completed_at", nullable=True),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_ai_job_tenant_idempotency"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_ai_job_id_tenant"),
        sa.CheckConstraint(f"status in {AI_JOB_STATUSES}", name="ck_ai_job_status"),
    )
    op.create_index(
        "ix_ai_job_tenant_status_created", "ai_job", ["tenant_id", "status", "created_at"]
    )

    # 3. ai_result
    op.create_table(
        "ai_result",
        _pk(),
        _tenant(),
        sa.Column("job_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("output_json", pg.JSONB, nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("validation_status", sa.String(20), nullable=False),
        sa.Column("human_review_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("apply_status", sa.String(20), nullable=False, server_default="not_applicable"),
        sa.Column("apply_error_code", sa.String(80), nullable=True),
        _ts("applied_at", nullable=True),
        sa.Column("provenance_json", pg.JSONB, nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["job_id", "tenant_id"],
            ["ai_job.id", "ai_job.tenant_id"],
            name="fk_ai_result_job_tenant",
        ),
        sa.UniqueConstraint("id", "tenant_id", name="uq_ai_result_id_tenant"),
        sa.CheckConstraint(
            f"validation_status in {VALIDATION_STATUSES}", name="ck_ai_result_validation"
        ),
        sa.CheckConstraint(
            f"human_review_status in {HUMAN_REVIEW_STATUSES}", name="ck_ai_result_review_status"
        ),
        sa.CheckConstraint(f"apply_status in {APPLY_STATUSES}", name="ck_ai_result_apply_status"),
    )
    op.create_index("ix_ai_result_tenant_job", "ai_result", ["tenant_id", "job_id"])

    # 4. ai_review (strictly append-only)
    op.create_table(
        "ai_review",
        _pk(),
        _tenant(),
        sa.Column("result_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("reviewer_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("edited_output_json", pg.JSONB, nullable=True),
        sa.Column("reason", sa.String(1000), nullable=True),
        _ts("reviewed_at", nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["result_id", "tenant_id"],
            ["ai_result.id", "ai_result.tenant_id"],
            name="fk_ai_review_result_tenant",
        ),
        sa.CheckConstraint(f"decision in {REVIEW_DECISIONS}", name="ck_ai_review_decision"),
    )
    op.create_index("ix_ai_review_tenant_result", "ai_review", ["tenant_id", "result_id"])
    op.execute(
        """
        CREATE FUNCTION prevent_ai_review_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'ai_review is append-only';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER trg_ai_review_immutable
            BEFORE UPDATE OR DELETE ON ai_review
            FOR EACH ROW EXECUTE FUNCTION prevent_ai_review_mutation();
        """
    )

    # 5. ai_quota_counter
    op.create_table(
        "ai_quota_counter",
        _pk(),
        _tenant(),
        sa.Column("period_key", sa.String(16), nullable=False),
        sa.Column("jobs_reserved", sa.Integer, nullable=False, server_default="0"),
        sa.Column("tokens_reserved", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("jobs_limit", sa.Integer, nullable=False),
        sa.Column("tokens_limit", sa.BigInteger, nullable=False),
        _ts("updated_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "period_key", name="uq_ai_quota_tenant_period"),
    )

    # 6. ai_usage_ledger (strictly append-only)
    op.create_table(
        "ai_usage_ledger",
        _pk(),
        _tenant(),
        sa.Column("job_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_id", sa.String(60), nullable=False),
        sa.Column("model_id", sa.String(120), nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("estimated_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        _ts("recorded_at", nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["job_id", "tenant_id"],
            ["ai_job.id", "ai_job.tenant_id"],
            name="fk_ai_usage_ledger_job_tenant",
        ),
    )
    op.create_index(
        "ix_ai_usage_ledger_tenant_recorded", "ai_usage_ledger", ["tenant_id", "recorded_at"]
    )
    op.execute(
        """
        CREATE FUNCTION prevent_ai_usage_ledger_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'ai_usage_ledger is append-only';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER trg_ai_usage_ledger_immutable
            BEFORE UPDATE OR DELETE ON ai_usage_ledger
            FOR EACH ROW EXECUTE FUNCTION prevent_ai_usage_ledger_mutation();
        """
    )

    # 7. document_extraction & document_chunk (derived FTS retrieval index)
    op.create_table(
        "document_extraction",
        _pk(),
        _tenant(),
        sa.Column("source_module", sa.String(40), nullable=False),
        sa.Column("source_document_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("engine", sa.String(40), nullable=False),
        sa.Column("engine_version", sa.String(40), nullable=False),
        sa.Column("page_count", sa.Integer, nullable=False, server_default="1"),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "tenant_id",
            "source_module",
            "source_document_id",
            "source_sha256",
            name="uq_doc_extraction_source_hash",
        ),
        sa.UniqueConstraint("id", "tenant_id", name="uq_doc_extraction_id_tenant"),
    )

    op.create_table(
        "document_chunk",
        _pk(),
        _tenant(),
        sa.Column("extraction_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("page_no", sa.Integer, nullable=False, server_default="1"),
        sa.Column("section_label", sa.String(200), nullable=True),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("tsv", pg.TSVECTOR, nullable=False),
        sa.ForeignKeyConstraint(
            ["extraction_id", "tenant_id"],
            ["document_extraction.id", "document_extraction.tenant_id"],
            name="fk_doc_chunk_extraction_tenant",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_doc_chunk_tenant_extraction_ordinal",
        "document_chunk",
        ["tenant_id", "extraction_id", "ordinal"],
    )
    op.create_index("ix_doc_chunk_tsv_gin", "document_chunk", ["tsv"], postgresql_using="gin")

    # 8. Forced RLS on all tenant-scoped tables
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )

    # 9. Least-privilege grants to runtime role
    g = f"GRANT %s ON %s TO {APP_ROLE}"
    for privs, table in (
        ("SELECT, INSERT, UPDATE", "prompt_template"),
        ("SELECT, INSERT, UPDATE", "ai_job"),
        ("SELECT, INSERT, UPDATE", "ai_result"),
        ("SELECT, INSERT", "ai_review"),
        ("SELECT, INSERT, UPDATE", "ai_quota_counter"),
        ("SELECT, INSERT", "ai_usage_ledger"),
        ("SELECT, INSERT, UPDATE, DELETE", "document_extraction"),
        ("SELECT, INSERT, DELETE", "document_chunk"),
    ):
        op.execute(g % (privs, table))


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ai_usage_ledger_immutable ON ai_usage_ledger")
    op.execute("DROP FUNCTION IF EXISTS prevent_ai_usage_ledger_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_ai_review_immutable ON ai_review")
    op.execute("DROP FUNCTION IF EXISTS prevent_ai_review_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_prompt_template_immutable ON prompt_template")
    op.execute("DROP FUNCTION IF EXISTS prevent_published_prompt_mutation()")

    for table in reversed(TENANT_TABLES):
        op.drop_table(table)
    op.drop_table("prompt_template")
