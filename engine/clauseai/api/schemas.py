"""Response models shared by API routers."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..models import AnalysisOptions
from ..storage.repositories import (
    AnalysisRecord,
    ChatMessageRecord,
    ChatThreadRecord,
    DocumentRecord,
)


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str | None = None
    mime: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    page_count: int | None = None
    word_count: int | None = None
    created_at: str | None = None

    @classmethod
    def from_record(cls, record: DocumentRecord) -> DocumentSummary:
        return cls(
            id=record.id,
            filename=record.filename,
            mime=record.mime,
            sha256=record.sha256,
            size_bytes=record.size_bytes,
            page_count=record.page_count,
            word_count=record.word_count,
            created_at=record.created_at,
        )


class DocumentPage(BaseModel):
    items: list[DocumentSummary]
    total: int
    limit: int
    offset: int


class AnalysisCreate(BaseModel):
    document_id: str
    options: AnalysisOptions = Field(default_factory=AnalysisOptions)


class AnalysisAccepted(BaseModel):
    analysis_id: str
    job_id: str


class AnalysisSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    status: str
    depth: str | None = None
    jurisdiction: str | None = None
    risk_score: int | None = None
    risk_level: str | None = None
    error: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    completed_at: str | None = None

    @classmethod
    def from_record(cls, record: AnalysisRecord) -> AnalysisSummary:
        return cls.model_validate(record, from_attributes=True)


class AnalysisPage(BaseModel):
    items: list[AnalysisSummary]
    total: int
    limit: int
    offset: int


class AnalysisProgress(BaseModel):
    analysis_id: str
    status: str
    progress: int = 0
    job_id: str | None = None


class ChatRequestIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    thread_id: str | None = None


class ChatThreadTitle(BaseModel):
    thread_id: str
    title: str | None = None


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    thread_id: str
    role: str
    content: str
    citations: list[str] = Field(default_factory=list)
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int | None = None
    created_at: str

    @classmethod
    def from_record(cls, record: ChatMessageRecord) -> ChatMessageOut:
        return cls.model_validate(record, from_attributes=True)


class ChatThreadSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    analysis_id: str
    title: str | None = None
    created_at: str

    @classmethod
    def from_record(cls, record: ChatThreadRecord) -> ChatThreadSummary:
        return cls.model_validate(record, from_attributes=True)


class ChatThreadDetail(ChatThreadSummary):
    messages: list[ChatMessageOut] = Field(default_factory=list)


class ChatThreadPage(BaseModel):
    items: list[ChatThreadSummary]
    total: int


class BootstrapStatus(BaseModel):
    required: bool


class CsrfResponse(BaseModel):
    csrf_token: str


class RegisterIn(BaseModel):
    username: str
    password: str
    email: str | None = None
    display_name: str | None = None
    bootstrap_token: str | None = None
    invite_code: str | None = None
    accept_disclaimer: bool = False


class InviteCreateIn(BaseModel):
    role: Literal["admin", "analyst", "viewer"] = "analyst"
    expires_hours: int = Field(default=72, ge=1, le=8760)
    max_uses: int = Field(default=1, ge=1, le=100)


class InviteCreated(BaseModel):
    id: str
    code: str
    role: str
    expires_at: str | None = None
    max_uses: int
    uses: int = 0
    created_at: str


class InviteOut(BaseModel):
    id: str
    role: str
    expires_at: str | None = None
    max_uses: int
    uses: int = 0
    revoked_at: str | None = None
    created_by: str | None = None
    created_at: str
    usable: bool = True


class InvitePage(BaseModel):
    items: list[InviteOut]
    total: int


class UserCreateIn(BaseModel):
    username: str
    password: str
    email: str | None = None
    display_name: str | None = None
    role: Literal["admin", "analyst", "viewer"] = "analyst"
    must_change_password: bool = True


class UserPatchIn(BaseModel):
    display_name: str | None = None
    email: str | None = None
    role: Literal["admin", "analyst", "viewer"] | None = None
    status: Literal["active", "disabled"] | None = None


class UserPasswordResetOut(BaseModel):
    user: UserOut
    temporary_password: str


class UserPage(BaseModel):
    items: list[UserOut]
    total: int


class LoginIn(BaseModel):
    identifier: str
    password: str
    remember: bool = False


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str


class ProfileUpdate(BaseModel):
    display_name: str | None = None
    email: str | None = None


class AccountDeleteIn(BaseModel):
    password: str
    confirm_username: str


class RecoveryForgotIn(BaseModel):
    identifier: str


class RecoveryResetIn(BaseModel):
    identifier: str
    recovery_code: str
    new_password: str


class RecoveryRegenerateIn(BaseModel):
    password: str


class RecoveryStatusOut(BaseModel):
    total: int
    remaining: int


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


class UserOut(BaseModel):
    id: str
    username: str
    email: str | None = None
    display_name: str
    role: str
    status: str
    must_change_password: bool = False
    created_at: str | None = None


class RegisterOut(BaseModel):
    user: UserOut
    recovery_codes: list[str]


class LoginOut(BaseModel):
    user: UserOut
    csrf_token: str
    session_id: str
    expires_at: str


class MeOut(BaseModel):
    user: UserOut
    session_id: str | None = None
    token_id: str | None = None
    scopes: list[str] = Field(default_factory=list)
    is_admin: bool = False


class SessionOut(BaseModel):
    id: str
    ip: str | None = None
    user_agent: str | None = None
    created_at: str
    last_seen_at: str
    expires_at: str
    current: bool = False


class SessionPage(BaseModel):
    items: list[SessionOut]


class TokenCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[str] = Field(default_factory=lambda: ["read"], min_length=1)
    expires_days: int | None = Field(default=None, ge=1, le=365)


class TokenOut(BaseModel):
    id: str
    name: str
    scopes: list[str]
    last_used_at: str | None = None
    expires_at: str | None = None
    created_at: str


class TokenCreated(TokenOut):
    token: str


class TokenPage(BaseModel):
    items: list[TokenOut]


class SettingsOut(BaseModel):
    settings: dict[str, Any]
    overrides: dict[str, Any]
    updated_at: str | None = None


class RulePackInfo(BaseModel):
    id: str
    name: str
    version: str
    jurisdiction: str
    source: str | None = None
    enabled: bool = True
    built_in: bool = False
    rule_count: int = 0
    protection_count: int = 0


class RulePackPage(BaseModel):
    items: list[RulePackInfo]


class RulePackImported(BaseModel):
    pack: RulePackInfo


class AuditEventOut(BaseModel):
    id: str
    user_id: str | None = None
    action: str
    entity: str | None = None
    entity_id: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    ip: str | None = None
    created_at: str


class AuditPage(BaseModel):
    items: list[AuditEventOut]
    total: int
    limit: int
    offset: int


class ReadinessCheck(BaseModel):
    ok: bool
    detail: str | None = None


class ReadinessOut(BaseModel):
    status: str
    version: str
    checks: dict[str, ReadinessCheck]


class OnboardingStepOut(BaseModel):
    id: str
    label: str
    complete: bool


class OnboardingStatusOut(BaseModel):
    status: str
    steps: list[OnboardingStepOut]
    state: dict[str, Any]


class OnboardingStepIn(BaseModel):
    step: str
    values: dict[str, Any] = Field(default_factory=dict)


class OnboardingCompleteOut(BaseModel):
    status: str
    completed_at: str | None = None
    state: dict[str, Any]


class OnboardingSmokeIn(BaseModel):
    use_llm: bool = False


class RestoreIn(BaseModel):
    name: str
    confirm: bool = False


class DeleteAllIn(BaseModel):
    confirmation: str = ""


class ProviderPresetOut(BaseModel):
    id: str
    label: str
    type: str
    base_url: str
    description: str
    local: bool
    requires_key: bool
    requires_base_url: bool
    api_version: str | None = None
    api_key_header: str | None = None
    embedding_supported: bool
    task_models: dict[str, str]
    model_hints: dict[str, list[str]]


class ProviderOut(BaseModel):
    id: str
    label: str
    type: str
    base_url: str
    enabled: bool
    local: bool
    preset: str | None = None
    source: str
    removable: bool
    has_api_key: bool
    api_key_hint: str | None = None
    api_version: str | None = None
    api_key_header: str | None = None
    capabilities: list[str]
    requires_key: bool
    embedding_supported: bool
    model_hints: dict[str, list[str]] = Field(default_factory=dict)


class ProviderTaskOut(BaseModel):
    provider: str
    model: str
    temperature: float = 0.2
    max_tokens: int = 1200
    context: int = 8192
    timeout_s: float = 120.0
    dimensions: int | None = None
    batch_size: int = 32


class ProviderPage(BaseModel):
    presets: list[ProviderPresetOut]
    providers: list[ProviderOut]
    tasks: dict[str, ProviderTaskOut]
    offline: bool
    online_active: list[str] = Field(default_factory=list)
    can_restore_offline: bool = False
    updated_at: str | None = None


class ProviderCreateIn(BaseModel):
    preset: str
    provider_id: str | None = None
    label: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    api_version: str | None = None
    api_key_header: str | None = None
    enabled: bool = True
    allow_online: bool = False


class ProviderUpdateIn(BaseModel):
    label: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    api_version: str | None = None
    api_key_header: str | None = None
    enabled: bool | None = None
    allow_online: bool = False


class ProviderTestOut(BaseModel):
    ok: bool
    provider: str
    version: str | None = None
    models: list[str]
    model_count: int
    error: str | None = None
    duration_ms: int


class ProviderRoutingTaskIn(BaseModel):
    provider: str
    model: str


class ProviderRoutingIn(BaseModel):
    tasks: dict[str, ProviderRoutingTaskIn]
    allow_online: bool = False


__all__ = [
    "AnalysisAccepted",
    "AnalysisCreate",
    "AnalysisPage",
    "AnalysisProgress",
    "AnalysisSummary",
    "AuditEventOut",
    "AuditPage",
    "BootstrapStatus",
    "ChatMessageOut",
    "ChatRequestIn",
    "ChatThreadDetail",
    "ChatThreadPage",
    "ChatThreadSummary",
    "ChatThreadTitle",
    "CsrfResponse",
    "DeleteAllIn",
    "DocumentPage",
    "DocumentSummary",
    "LoginIn",
    "LoginOut",
    "MeOut",
    "OnboardingCompleteOut",
    "OnboardingSmokeIn",
    "OnboardingStatusOut",
    "OnboardingStepIn",
    "OnboardingStepOut",
    "PasswordChangeIn",
    "ProfileUpdate",
    "ProviderCreateIn",
    "ProviderOut",
    "ProviderPage",
    "ProviderPresetOut",
    "ProviderRoutingIn",
    "ProviderRoutingTaskIn",
    "ProviderTaskOut",
    "ProviderTestOut",
    "ProviderUpdateIn",
    "RegisterIn",
    "ReadinessCheck",
    "ReadinessOut",
    "RegisterOut",
    "RestoreIn",
    "RulePackImported",
    "RulePackInfo",
    "RulePackPage",
    "SessionOut",
    "SessionPage",
    "TokenCreateIn",
    "TokenCreated",
    "TokenOut",
    "SettingsOut",
    "TokenPage",
    "UserOut",
]
