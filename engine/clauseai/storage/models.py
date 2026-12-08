"""Persistent models for accounts, sessions, and access control.

The initial Alembic migration is authoritative for the physical schema. These
mapped classes mirror it and are used by repositories and services. Add new
tables in the milestone that owns them; keep constraint and index names in sync
with the migration so autogenerate stays quiet.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    PrimaryKeyConstraint,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def new_id() -> str:
    """Return a random UUID string used as a primary key."""
    return str(uuid.uuid4())


def utcnow() -> str:
    """Return the current UTC time as an ISO-8601 string with a ``Z`` suffix."""
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    username: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str | None] = mapped_column(Text, nullable=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    password_changed_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)
    role: Mapped[str] = mapped_column(
        Text, nullable=False, default="analyst", server_default=text("'analyst'")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    totp_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    disclaimer_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_users"),
        UniqueConstraint("username", name="uq_users_username"),
        UniqueConstraint("email", name="uq_users_email"),
    )

    @property
    def is_active(self) -> bool:
        return self.status == "active" and self.deleted_at is None


class PasswordHistory(Base):
    __tablename__ = "password_history"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    user_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "users.id",
            name="fk_password_history_user_id_users_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_password_history"),
        Index("ix_password_history_user_id", "user_id"),
    )


class RecoveryCode(Base):
    __tablename__ = "recovery_codes"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    user_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "users.id",
            name="fk_recovery_codes_user_id_users_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)
    used_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_recovery_codes"),
        Index("ix_recovery_codes_user_id", "user_id"),
    )


class UserSession(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    user_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("users.id", name="fk_sessions_user_id_users_id", ondelete="CASCADE"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(Text, nullable=False)
    csrf_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)
    last_seen_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    revoked_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_sessions"),
        UniqueConstraint("token_hash", name="uq_sessions_token_hash"),
        Index("ix_sessions_user_id_expires_at", "user_id", "expires_at"),
    )

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None and self.expires_at > utcnow()


class LoginAttempt(Base):
    __tablename__ = "login_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    identifier: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_id: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey(
            "users.id",
            name="fk_login_attempts_user_id_users_id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)

    __table_args__ = (
        Index("ix_login_attempts_identifier_created_at", "identifier", "created_at"),
        Index("ix_login_attempts_ip_created_at", "ip", "created_at"),
    )


class Invite(Base):
    __tablename__ = "invites"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey("users.id", name="fk_invites_created_by_users_id", ondelete="SET NULL"),
        nullable=True,
    )
    max_uses: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    uses: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    expires_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)
    revoked_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_invites"),
        UniqueConstraint("code_hash", name="uq_invites_code_hash"),
    )


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    user_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("users.id", name="fk_api_tokens_user_id_users_id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False)
    scopes: Mapped[str] = mapped_column(Text, nullable=False)
    last_used_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_api_tokens"),
        UniqueConstraint("token_hash", name="uq_api_tokens_token_hash"),
        Index("ix_api_tokens_user_id", "user_id"),
    )


class Setting(Base):
    """A runtime override of one app-settings subtree (key-value JSON)."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(Text, nullable=False)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (PrimaryKeyConstraint("key", name="pk_settings"),)


class RulePackRow(Base):
    __tablename__ = "rule_packs"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    jurisdiction: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    rules_json: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_rule_packs"),
        Index("ix_rule_packs_name_version", "name", "version"),
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    user_id: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey("users.id", name="fk_audit_events_user_id_users_id", ondelete="SET NULL"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity: Mapped[str | None] = mapped_column(Text, nullable=True)
    entity_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_audit_events"),
        Index("ix_audit_events_created_at", "created_at"),
        Index("ix_audit_events_entity_entity_id", "entity", "entity_id"),
    )


class UserSetting(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("users.id", name="fk_user_settings_user_id_users_id", ondelete="CASCADE"),
        nullable=False,
    )
    settings_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (PrimaryKeyConstraint("user_id", name="pk_user_settings"),)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    user_id: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey("users.id", name="fk_documents_user_id_users_id", ondelete="SET NULL"),
        nullable=True,
    )
    filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    mime: Mapped[str | None] = mapped_column(Text, nullable=True)
    sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    word_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    blob_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str | None] = mapped_column(Text, nullable=True, default=utcnow)
    deleted_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_documents"),
        Index("ix_documents_user_id_created_at", "user_id", "created_at"),
        Index("ix_documents_sha256", "sha256"),
    )

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None


class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    document_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "documents.id",
            name="fk_document_versions_document_id_documents_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    blob_path: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_document_versions"),
        UniqueConstraint("document_id", "version", name="uq_document_versions_document_id_version"),
        Index("ix_document_versions_sha256", "sha256"),
    )


class Analysis(Base):
    __tablename__ = "analyses"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    document_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("documents.id", name="fk_analyses_document_id_documents_id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    depth: Mapped[str | None] = mapped_column(Text, nullable=True)
    jurisdiction: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_schema: Mapped[int | None] = mapped_column(Integer, nullable=True)
    risk_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    risk_level: Mapped[str | None] = mapped_column(Text, nullable=True)
    coverage_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str | None] = mapped_column(Text, nullable=True, default=utcnow)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_analyses"),
        Index("ix_analyses_document_id_created_at", "document_id", "created_at"),
        Index("ix_analyses_status_created_at", "status", "created_at"),
    )


class ClauseRow(Base):
    __tablename__ = "clauses"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    analysis_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("analyses.id", name="fk_clauses_analysis_id_analyses_id", ondelete="CASCADE"),
        nullable=False,
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str | None] = mapped_column(Text, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(Text, nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_clauses"),
        Index("ix_clauses_analysis_id_idx", "analysis_id", "idx"),
    )


class ChunkRow(Base):
    """A retrievable span of a document (see :mod:`clauseai.rag.chunker`)."""

    __tablename__ = "chunks"

    id: Mapped[str] = mapped_column(Text, nullable=False)
    analysis_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("analyses.id", name="fk_chunks_analysis_id_analyses_id", ondelete="CASCADE"),
        nullable=False,
    )
    clause_id: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey("clauses.id", name="fk_chunks_clause_id_clauses_id", ondelete="SET NULL"),
        nullable=True,
    )
    section: Mapped[str | None] = mapped_column(Text, nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_chunks"),
        Index("ix_chunks_analysis_id", "analysis_id"),
        Index("ix_chunks_clause_id", "clause_id"),
    )


class ChunkEmbeddingRow(Base):
    """One vector per chunk, packed as little-endian float32."""

    __tablename__ = "chunk_embeddings"

    chunk_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("chunks.id", name="fk_chunk_embeddings_chunk_id_chunks_id"),
        nullable=False,
    )
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    __table_args__ = (PrimaryKeyConstraint("chunk_id", name="pk_chunk_embeddings"),)


class RiskRow(Base):
    __tablename__ = "risks"

    id: Mapped[str] = mapped_column(Text, nullable=False)
    analysis_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("analyses.id", name="fk_risks_analysis_id_analyses_id", ondelete="CASCADE"),
        nullable=False,
    )
    rule_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    dimension: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    section: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    recommendation: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_risks"),
        Index("ix_risks_analysis_id_severity", "analysis_id", "severity"),
    )


class MissingClauseRow(Base):
    __tablename__ = "missing_clauses"

    id: Mapped[str] = mapped_column(Text, nullable=False)
    analysis_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "analyses.id",
            name="fk_missing_clauses_analysis_id_analyses_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    importance: Mapped[str | None] = mapped_column(Text, nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_clause: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_by: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_missing_clauses"),
        Index("ix_missing_clauses_analysis_id", "analysis_id"),
    )


class DimensionScoreRow(Base):
    __tablename__ = "dimension_scores"

    analysis_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "analyses.id",
            name="fk_dimension_scores_analysis_id_analyses_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    dimension: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (PrimaryKeyConstraint("analysis_id", "dimension", name="pk_dimension_scores"),)


class ChatThread(Base):
    __tablename__ = "chat_threads"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    analysis_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "analyses.id", name="fk_chat_threads_analysis_id_analyses_id", ondelete="CASCADE"
        ),
        nullable=False,
    )
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_chat_threads"),
        Index("ix_chat_threads_analysis_id", "analysis_id"),
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    thread_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(
            "chat_threads.id", name="fk_chat_messages_thread_id_chat_threads_id", ondelete="CASCADE"
        ),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_chat_messages"),
        Index("ix_chat_messages_thread_id_created_at", "thread_id", "created_at"),
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(Text, nullable=False, default=new_id)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    progress: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=2, server_default=text("2")
    )
    cancel_requested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_until: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_jobs"),
        Index("ix_jobs_status_created_at", "status", "created_at"),
        Index("ix_jobs_lease_until", "lease_until"),
    )

    @property
    def is_terminal(self) -> bool:
        return self.status in {"succeeded", "failed", "cancelled"}


class JobEvent(Base):
    __tablename__ = "job_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("jobs.id", name="fk_job_events_job_id_jobs_id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utcnow)

    __table_args__ = (UniqueConstraint("job_id", "seq", name="uq_job_events_job_id_seq"),)


__all__ = [
    "Analysis",
    "ApiToken",
    "AuditEvent",
    "ChatMessage",
    "ChatThread",
    "ChunkEmbeddingRow",
    "ChunkRow",
    "ClauseRow",
    "DimensionScoreRow",
    "Document",
    "DocumentVersion",
    "Invite",
    "Job",
    "JobEvent",
    "LoginAttempt",
    "MissingClauseRow",
    "PasswordHistory",
    "RecoveryCode",
    "RiskRow",
    "RulePackRow",
    "Setting",
    "User",
    "UserSession",
    "UserSetting",
    "new_id",
    "utcnow",
]
