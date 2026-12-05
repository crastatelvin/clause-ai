"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-12-05

Creates the complete local-first schema from docs/IMPLEMENTATION_PLAN.md §10:
accounts and sessions, documents and versions, analyses and findings, chat,
durable jobs, audit, settings, rule packs, and retrieval tables.

SQLite stores every textual value as TEXT; timestamps are ISO-8601 UTC strings.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _pk(table: str, *columns: str) -> sa.PrimaryKeyConstraint:
    return sa.PrimaryKeyConstraint(*columns, name=f"pk_{table}")


def _uq(table: str, *columns: str) -> sa.UniqueConstraint:
    return sa.UniqueConstraint(*columns, name=f"uq_{table}_{'_'.join(columns)}")


def _fk(
    table: str,
    column: str,
    reference: str,
    *,
    ondelete: str = "CASCADE",
) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column],
        [reference],
        name=f"fk_{table}_{column}_{reference.replace('.', '_')}",
        ondelete=ondelete,
    )


def upgrade() -> None:
    # ------------------------------------------------------------------ #
    # Accounts, sessions, and access control
    # ------------------------------------------------------------------ #
    op.create_table(
        "users",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("password_changed_at", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False, server_default=sa.text("'analyst'")),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'active'")),
        sa.Column(
            "must_change_password",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("totp_secret", sa.Text(), nullable=True),
        sa.Column("totp_enabled", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("disclaimer_version", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        _pk("users", "id"),
        _uq("users", "username"),
        _uq("users", "email"),
    )

    op.create_table(
        "password_history",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("password_history", "id"),
        _fk("password_history", "user_id", "users.id"),
    )
    op.create_index("ix_password_history_user_id", "password_history", ["user_id"])

    op.create_table(
        "recovery_codes",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("used_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("recovery_codes", "id"),
        _fk("recovery_codes", "user_id", "users.id"),
    )
    op.create_index("ix_recovery_codes_user_id", "recovery_codes", ["user_id"])

    op.create_table(
        "sessions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("csrf_hash", sa.Text(), nullable=True),
        sa.Column("ip", sa.Text(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.Text(), nullable=False),
        sa.Column("revoked_at", sa.Text(), nullable=True),
        _pk("sessions", "id"),
        _uq("sessions", "token_hash"),
        _fk("sessions", "user_id", "users.id"),
    )
    op.create_index("ix_sessions_user_id_expires_at", "sessions", ["user_id", "expires_at"])

    op.create_table(
        "login_attempts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("identifier", sa.Text(), nullable=True),
        sa.Column("ip", sa.Text(), nullable=True),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("login_attempts", "id"),
        _fk("login_attempts", "user_id", "users.id", ondelete="SET NULL"),
    )
    op.create_index(
        "ix_login_attempts_identifier_created_at",
        "login_attempts",
        ["identifier", "created_at"],
    )
    op.create_index("ix_login_attempts_ip_created_at", "login_attempts", ["ip", "created_at"])

    op.create_table(
        "invites",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=True),
        sa.Column("max_uses", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("uses", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("expires_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("revoked_at", sa.Text(), nullable=True),
        _pk("invites", "id"),
        _uq("invites", "code_hash"),
        _fk("invites", "created_by", "users.id", ondelete="SET NULL"),
    )

    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("scopes", sa.Text(), nullable=False),
        sa.Column("last_used_at", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.Text(), nullable=True),
        sa.Column("revoked_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("api_tokens", "id"),
        _uq("api_tokens", "token_hash"),
        _fk("api_tokens", "user_id", "users.id"),
    )
    op.create_index("ix_api_tokens_user_id", "api_tokens", ["user_id"])

    op.create_table(
        "user_settings",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("settings_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        _pk("user_settings", "user_id"),
        _fk("user_settings", "user_id", "users.id"),
    )

    # ------------------------------------------------------------------ #
    # Documents and versions
    # ------------------------------------------------------------------ #
    op.create_table(
        "documents",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("filename", sa.Text(), nullable=True),
        sa.Column("mime", sa.Text(), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("word_count", sa.Integer(), nullable=True),
        sa.Column("blob_path", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=True),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        _pk("documents", "id"),
        _fk("documents", "user_id", "users.id", ondelete="SET NULL"),
    )
    op.create_index("ix_documents_user_id_created_at", "documents", ["user_id", "created_at"])
    op.create_index("ix_documents_sha256", "documents", ["sha256"])

    op.create_table(
        "document_versions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("blob_path", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("document_versions", "id"),
        _uq("document_versions", "document_id", "version"),
        _fk("document_versions", "document_id", "documents.id"),
    )
    op.create_index("ix_document_versions_sha256", "document_versions", ["sha256"])

    # ------------------------------------------------------------------ #
    # Analyses, findings, and retrieval
    # ------------------------------------------------------------------ #
    op.create_table(
        "analyses",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("depth", sa.Text(), nullable=True),
        sa.Column("jurisdiction", sa.Text(), nullable=True),
        sa.Column("language", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=True),
        sa.Column("report_schema", sa.Integer(), nullable=True),
        sa.Column("risk_score", sa.Integer(), nullable=True),
        sa.Column("risk_level", sa.Text(), nullable=True),
        sa.Column("coverage_json", sa.Text(), nullable=True),
        sa.Column("summary_json", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=True),
        sa.Column("started_at", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.Text(), nullable=True),
        _pk("analyses", "id"),
        _fk("analyses", "document_id", "documents.id"),
    )
    op.create_index("ix_analyses_document_id_created_at", "analyses", ["document_id", "created_at"])
    op.create_index("ix_analyses_status_created_at", "analyses", ["status", "created_at"])

    op.create_table(
        "clauses",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("analysis_id", sa.Text(), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("type", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("section", sa.Text(), nullable=True),
        sa.Column("page", sa.Integer(), nullable=True),
        _pk("clauses", "id"),
        _fk("clauses", "analysis_id", "analyses.id"),
    )
    op.create_index("ix_clauses_analysis_id_idx", "clauses", ["analysis_id", "idx"])

    op.create_table(
        "risks",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("analysis_id", sa.Text(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("dimension", sa.Text(), nullable=True),
        sa.Column("severity", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("section", sa.Text(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column("recommendation", sa.Text(), nullable=True),
        sa.Column("evidence_json", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), nullable=True),
        _pk("risks", "id"),
        _fk("risks", "analysis_id", "analyses.id"),
    )
    op.create_index("ix_risks_analysis_id_severity", "risks", ["analysis_id", "severity"])

    op.create_table(
        "missing_clauses",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("analysis_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("importance", sa.Text(), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("suggested_clause", sa.Text(), nullable=True),
        sa.Column("detected_by", sa.Text(), nullable=True),
        _pk("missing_clauses", "id"),
        _fk("missing_clauses", "analysis_id", "analyses.id"),
    )
    op.create_index("ix_missing_clauses_analysis_id", "missing_clauses", ["analysis_id"])

    op.create_table(
        "dimension_scores",
        sa.Column("analysis_id", sa.Text(), nullable=False),
        sa.Column("dimension", sa.Text(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("finding_count", sa.Integer(), nullable=False),
        _pk("dimension_scores", "analysis_id", "dimension"),
        _fk("dimension_scores", "analysis_id", "analyses.id"),
    )

    op.create_table(
        "chat_threads",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("analysis_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("chat_threads", "id"),
        _fk("chat_threads", "analysis_id", "analyses.id"),
    )
    op.create_index("ix_chat_threads_analysis_id", "chat_threads", ["analysis_id"])

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("thread_id", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations_json", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("chat_messages", "id"),
        _fk("chat_messages", "thread_id", "chat_threads.id"),
    )
    op.create_index("ix_chat_messages_thread_id_created_at", "chat_messages", ["thread_id", "created_at"])

    op.create_table(
        "chunks",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("analysis_id", sa.Text(), nullable=False),
        sa.Column("clause_id", sa.Text(), nullable=True),
        sa.Column("section", sa.Text(), nullable=True),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        _pk("chunks", "id"),
        _fk("chunks", "analysis_id", "analyses.id"),
        _fk("chunks", "clause_id", "clauses.id", ondelete="SET NULL"),
    )
    op.create_index("ix_chunks_analysis_id", "chunks", ["analysis_id"])
    op.create_index("ix_chunks_clause_id", "chunks", ["clause_id"])

    op.create_table(
        "chunk_embeddings",
        sa.Column("chunk_id", sa.Text(), nullable=False),
        sa.Column("dim", sa.Integer(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        _pk("chunk_embeddings", "chunk_id"),
        _fk("chunk_embeddings", "chunk_id", "chunks.id"),
    )

    op.execute(
        "CREATE VIRTUAL TABLE chunks_fts USING fts5("
        "text, content='chunks', content_rowid='rowid')"
    )

    # ------------------------------------------------------------------ #
    # Durable jobs, model runs, audit, settings, rules
    # ------------------------------------------------------------------ #
    op.create_table(
        "jobs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("2")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("started_at", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.Text(), nullable=True),
        sa.Column("lease_until", sa.Text(), nullable=True),
        _pk("jobs", "id"),
    )
    op.create_index("ix_jobs_status_created_at", "jobs", ["status", "created_at"])
    op.create_index("ix_jobs_lease_until", "jobs", ["lease_until"])

    op.create_table(
        "job_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Text(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("job_events", "id"),
        _uq("job_events", "job_id", "seq"),
        _fk("job_events", "job_id", "jobs.id"),
    )

    op.create_table(
        "model_runs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("analysis_id", sa.Text(), nullable=True),
        sa.Column("task", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("model_runs", "id"),
        _fk("model_runs", "analysis_id", "analyses.id", ondelete="SET NULL"),
    )
    op.create_index("ix_model_runs_analysis_id", "model_runs", ["analysis_id"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("entity", sa.Text(), nullable=True),
        sa.Column("entity_id", sa.Text(), nullable=True),
        sa.Column("meta_json", sa.Text(), nullable=True),
        sa.Column("ip", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        _pk("audit_events", "id"),
        _fk("audit_events", "user_id", "users.id", ondelete="SET NULL"),
    )
    op.create_index("ix_audit_events_created_at", "audit_events", ["created_at"])
    op.create_index("ix_audit_events_entity_entity_id", "audit_events", ["entity", "entity_id"])

    op.create_table(
        "settings",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("value_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        _pk("settings", "key"),
    )

    op.create_table(
        "rule_packs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("jurisdiction", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("rules_json", sa.Text(), nullable=False),
        _pk("rule_packs", "id"),
    )
    op.create_index("ix_rule_packs_name_version", "rule_packs", ["name", "version"])


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS chunks_fts")

    op.drop_table("rule_packs")
    op.drop_table("settings")
    op.drop_table("audit_events")
    op.drop_table("model_runs")
    op.drop_table("job_events")
    op.drop_table("jobs")
    op.drop_table("chunk_embeddings")
    op.drop_table("chunks")
    op.drop_table("chat_messages")
    op.drop_table("chat_threads")
    op.drop_table("dimension_scores")
    op.drop_table("missing_clauses")
    op.drop_table("risks")
    op.drop_table("clauses")
    op.drop_table("analyses")
    op.drop_table("document_versions")
    op.drop_table("documents")
    op.drop_table("user_settings")
    op.drop_table("api_tokens")
    op.drop_table("invites")
    op.drop_table("login_attempts")
    op.drop_table("sessions")
    op.drop_table("recovery_codes")
    op.drop_table("password_history")
    op.drop_table("users")
