"""The ClauseAI report contract.

These pydantic models are the single source of truth for the API, CLI, MCP
tools, and exports. Changes are additive, or `report_schema` is bumped.

Example (abridged)::

    {
      "analysis_id": "an_01J...",
      "document": {"id": "doc_01J...", "filename": "nda.pdf", "mime": "application/pdf",
                   "sha256": "…", "size_bytes": 48213, "page_count": 4,
                   "word_count": 812, "char_count": 5210, "created_at": "2026-12-03T09:00:00Z"},
      "options": {"depth": "balanced", "jurisdiction": "generic", "use_llm": true},
      "risk_score": {"overall": 62, "level": "HIGH",
                     "counts": {"critical": 0, "high": 2, "medium": 3, "low": 1},
                     "formula_version": "1", "explanation": "Two high-severity findings…"},
      "risks": [{"id": "rf_…", "rule_id": "liability_uncapped", "name": "Uncapped liability",
                 "dimension": "liability", "severity": "high", "confidence": 0.92,
                 "evidence": {"char_start": 1204, "char_end": 1330, "excerpt": "…"},
                 "explanation": "…", "recommendation": "…", "source": "rule"}],
      "ai_analysis": {"status": "ok", "document_type": "mutual_nda", …},
      "coverage": {"sections_total": 9, "sections_analyzed": 9, "truncated": false, …},
      "provenance": {"app_version": "2.0.0", "report_schema": 2, "provider": "ollama", …}
    }
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

REPORT_SCHEMA_VERSION = 2
DISCLAIMER = (
    "ClauseAI is not a law firm and does not provide legal advice. This report is "
    "decision-support output and must be reviewed by a qualified professional."
)


class Severity(StrEnum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class Dimension(StrEnum):
    liability = "liability"
    termination = "termination"
    ip = "ip"
    non_compete = "non_compete"
    dispute = "dispute"
    payment = "payment"
    confidentiality = "confidentiality"
    warranty = "warranty"
    force_majeure = "force_majeure"


class AnalysisStatus(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class Depth(StrEnum):
    fast = "fast"
    balanced = "balanced"
    deep = "deep"


class DocumentInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    filename: str
    mime: str
    sha256: str
    size_bytes: int = Field(ge=0)
    page_count: int | None = Field(default=None, ge=0)
    word_count: int = Field(ge=0)
    char_count: int = Field(ge=0)
    created_at: datetime


class Clause(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    index: int = Field(ge=0)
    type: str
    text: str
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    section: str | None = None
    page: int | None = Field(default=None, ge=1)
    word_count: int = Field(ge=0)


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    level: int = Field(ge=1, le=6)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    page: int | None = Field(default=None, ge=1)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    excerpt: str
    sentence: str | None = None
    section: str | None = None


class RiskFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    rule_id: str
    name: str
    dimension: Dimension
    severity: Severity
    confidence: float = Field(ge=0, le=1)
    evidence: Evidence
    section: str | None = None
    explanation: str
    recommendation: str
    legal_basis: str | None = None
    source: Literal["rule", "llm", "hybrid"] = "rule"
    tags: list[str] = Field(default_factory=list)


class MissingClause(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    importance: Severity
    rationale: str
    suggested_clause: str | None = None
    detected_by: Literal["rule", "llm"] = "rule"


class RiskScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overall: int = Field(ge=0, le=100)
    level: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    counts: dict[Severity, int]
    formula_version: str
    explanation: str


class DimensionScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension: Dimension
    score: int = Field(ge=0, le=100)
    finding_count: int = Field(ge=0)


class Concern(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    why: str
    action: str
    clause_ids: list[str] = Field(default_factory=list)


class AIAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "partial", "disabled", "error"] = "disabled"
    document_type: str = "unknown"
    executive_summary: str = ""
    top_concerns: list[Concern] = Field(default_factory=list)
    negotiation_leverage: str = ""
    red_flags: str = ""
    overall_verdict: str = ""
    error: str | None = None

    @classmethod
    def disabled(cls, reason: str = "LLM analysis disabled") -> AIAnalysis:
        return cls(status="disabled", error=reason)


class Coverage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sections_total: int = Field(ge=0)
    sections_analyzed: int = Field(ge=0)
    chars_total: int = Field(ge=0)
    chars_analyzed: int = Field(ge=0)
    truncated: bool
    strategy: Literal["single_pass", "map_reduce", "rules_only"]


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_version: str
    report_schema: int = REPORT_SCHEMA_VERSION
    rules_version: str
    prompt_version: str
    provider: str
    model: str
    model_digest: str | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    duration_ms: int = Field(ge=0, default=0)


class AnalysisOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    depth: Depth = Depth.balanced
    jurisdiction: str = "generic"
    language: str = "en"
    use_llm: bool = True
    model: str | None = None
    include_clauses: bool = True
    # ``None`` means "use the install default" (analysis.redact_pii).
    redact_pii: bool | None = None


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_id: str
    document: DocumentInfo
    options: AnalysisOptions
    risk_score: RiskScore
    dimensions: list[DimensionScore]
    risks: list[RiskFinding]
    missing_clauses: list[MissingClause]
    clauses: list[Clause]
    sections: list[Section]
    ai_analysis: AIAnalysis
    coverage: Coverage
    provenance: Provenance
    disclaimer: str = DISCLAIMER

    @property
    def counts(self) -> dict[Severity, int]:
        return self.risk_score.counts


__all__ = [
    "AIAnalysis",
    "AnalysisOptions",
    "AnalysisStatus",
    "Clause",
    "Concern",
    "Coverage",
    "DISCLAIMER",
    "Depth",
    "Dimension",
    "DimensionScore",
    "DocumentInfo",
    "Evidence",
    "MissingClause",
    "Provenance",
    "REPORT_SCHEMA_VERSION",
    "Report",
    "RiskFinding",
    "RiskScore",
    "Section",
    "Severity",
]
