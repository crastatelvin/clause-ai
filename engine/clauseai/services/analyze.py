"""Rules-only analysis pipeline.

Upload parsing happens before this module is called in the API, but
``analyze_bytes`` is provided so a CLI, tests, and the API share one path from
raw bytes to a validated report. Every stage emits a progress event, and the
report always carries provenance: which rule pack ran, how much text was
covered, and whether the result was truncated.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from .. import __version__
from ..analysis import (
    MAX_CLAUSES,
    RulePack,
    compute_dimension_scores,
    compute_risk_score,
    evaluate,
    extract_structure,
    load_jurisdiction,
    split_clauses,
)
from ..errors import ValidationFailed
from ..llm.router import LLMRouter
from ..models import (
    AIAnalysis,
    AnalysisOptions,
    Clause,
    Coverage,
    Depth,
    DocumentInfo,
    Provenance,
    Report,
    Section,
)
from ..parsing import ParsedDocument, ParseLimits, parse_document
from ..prompts import PromptRegistry
from .llm_analysis import run_analysis_stage

Stage = Literal[
    "queued",
    "parsing",
    "extracting",
    "rules",
    "scoring",
    "llm",
    "building",
    "persisting",
    "complete",
    "error",
]

ProgressFn = Callable[["ProgressEvent"], None]

_MIME_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text": "text/plain",
}


@dataclass(frozen=True, slots=True)
class ProgressEvent:
    stage: Stage
    message: str
    percent: int
    detail: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 0 <= self.percent <= 100:
            raise ValueError("progress percent must be between 0 and 100")

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "message": self.message,
            "percent": self.percent,
            "detail": self.detail,
        }


def analyze(
    document: DocumentInfo,
    text: str,
    options: AnalysisOptions,
    *,
    progress: ProgressFn | None = None,
    pack: RulePack | None = None,
    router: LLMRouter | None = None,
    prompts: PromptRegistry | None = None,
    max_clauses: int = MAX_CLAUSES,
    analysis_id: str | None = None,
) -> Report:
    """Run extract → rules → score → optional LLM → build over parsed text."""
    if not text.strip():
        raise ValidationFailed("document text is empty; nothing to analyse")

    started = time.perf_counter()
    active_pack = pack or load_jurisdiction(options.jurisdiction)
    _emit(progress, "extracting", "extracting clauses and sections", 15)
    structure = extract_structure(text, max_clauses=max_clauses)
    if not structure.clauses:
        # A one-word or symbolic document is still analysable as one span.
        structure.clauses = split_clauses(text, max_clauses=max_clauses, min_chars=1)

    _emit(progress, "rules", "matching risk rules", 45)
    rules_result = evaluate(text, structure.clauses, structure.sections, pack=active_pack)

    _emit(progress, "scoring", "scoring findings", 70)
    risk_score = compute_risk_score(
        rules_result.findings,
        rules_result.missing,
        weights=active_pack.weights or None,
    )
    dimensions = compute_dimension_scores(rules_result.findings)

    if options.use_llm and options.depth != Depth.fast and router is not None:
        _emit(progress, "llm", "running local model", 80)
        stage = run_analysis_stage(
            text,
            structure.clauses,
            structure.sections,
            rules_result.findings,
            rules_result.missing,
            options,
            router=router,
            prompts=prompts,
        )
        ai_analysis = stage.ai
        coverage = Coverage(
            sections_total=len(structure.sections),
            sections_analyzed=stage.sections_analyzed,
            chars_total=len(text),
            chars_analyzed=stage.chars_analyzed,
            truncated=stage.truncated,
            strategy=stage.strategy,
        )
        provider = stage.provider
        model = stage.model
        prompt_version = stage.prompt_version
    else:
        reason = _llm_disabled_reason(options, router)
        _emit(progress, "llm", reason, 80)
        ai_analysis = AIAnalysis.disabled(reason)
        coverage = Coverage(
            sections_total=len(structure.sections),
            sections_analyzed=len(structure.sections),
            chars_total=len(text),
            chars_analyzed=len(text),
            truncated=False,
            strategy="rules_only",
        )
        provider = "rules"
        model = "rules-only"
        prompt_version = "none"

    _emit(progress, "building", "assembling report", 90)
    duration_ms = int((time.perf_counter() - started) * 1000)
    report = Report(
        analysis_id=analysis_id or _new_analysis_id(),
        document=document,
        options=options,
        risk_score=risk_score,
        dimensions=dimensions,
        risks=rules_result.findings,
        missing_clauses=rules_result.missing,
        clauses=structure.clauses if options.include_clauses else [],
        sections=structure.sections if options.include_clauses else [],
        ai_analysis=ai_analysis,
        coverage=coverage,
        provenance=Provenance(
            app_version=__version__,
            rules_version=active_pack.version_string,
            prompt_version=prompt_version,
            provider=provider,
            model=model,
            generated_at=datetime.now(UTC),
            duration_ms=duration_ms,
        ),
    )
    _emit(
        progress,
        "complete",
        "analysis complete",
        100,
        {"analysis_id": report.analysis_id, "risk_level": report.risk_score.level},
    )
    return report


def analyze_bytes(
    data: bytes,
    filename: str,
    options: AnalysisOptions,
    *,
    limits: ParseLimits | None = None,
    progress: ProgressFn | None = None,
    pack: RulePack | None = None,
    router: LLMRouter | None = None,
    prompts: PromptRegistry | None = None,
    max_clauses: int = MAX_CLAUSES,
    analysis_id: str | None = None,
    document_id: str | None = None,
    created_at: datetime | None = None,
) -> Report:
    """Parse bytes into a document and run the rules-only pipeline."""
    _emit(progress, "queued", "analysis queued", 0)
    _emit(progress, "parsing", "reading uploaded file", 5)
    parsed = parse_document(data, filename, limits=limits)
    document = document_from_parsed(parsed, data, document_id=document_id, created_at=created_at)
    return analyze(
        document,
        parsed.text,
        options,
        progress=progress,
        pack=pack,
        router=router,
        prompts=prompts,
        max_clauses=max_clauses,
        analysis_id=analysis_id,
    )


def document_from_parsed(
    parsed: ParsedDocument,
    data: bytes,
    *,
    document_id: str | None = None,
    created_at: datetime | None = None,
) -> DocumentInfo:
    digest = hashlib.sha256(data).hexdigest()
    return DocumentInfo(
        id=document_id or f"doc_{digest[:16]}",
        filename=parsed.filename,
        mime=_MIME_TYPES[parsed.file_type],
        sha256=digest,
        size_bytes=len(data),
        page_count=parsed.page_count,
        word_count=parsed.word_count,
        char_count=parsed.char_count,
        created_at=created_at or datetime.now(UTC),
    )


@dataclass(frozen=True, slots=True)
class Extraction:
    """A parsed document with its clause and section structure.

    The CLI's ``extract`` command prints this without running rules, and it is
    the same parse that ``analyze_bytes`` performs before analysis.
    """

    document: DocumentInfo
    text: str
    sections: list[Section]
    clauses: list[Clause]


def extract_document(
    data: bytes,
    filename: str,
    *,
    limits: ParseLimits | None = None,
    max_clauses: int = MAX_CLAUSES,
    document_id: str | None = None,
    created_at: datetime | None = None,
) -> Extraction:
    """Parse bytes and return the clause/section structure without scoring."""
    parsed = parse_document(data, filename, limits=limits)
    structure = extract_structure(parsed.text, max_clauses=max_clauses)
    if not structure.clauses:
        structure.clauses = split_clauses(parsed.text, max_clauses=max_clauses, min_chars=1)
    return Extraction(
        document=document_from_parsed(
            parsed, data, document_id=document_id, created_at=created_at
        ),
        text=parsed.text,
        sections=structure.sections,
        clauses=structure.clauses,
    )


def _llm_disabled_reason(options: AnalysisOptions, router: LLMRouter | None) -> str:
    if not options.use_llm:
        return "LLM analysis disabled by request"
    if options.depth == Depth.fast:
        return "LLM analysis skipped because depth is fast"
    if router is None:
        return "no model router configured"
    return "LLM analysis unavailable"


def _new_analysis_id() -> str:
    return f"an_{uuid.uuid4().hex[:24]}"


def _emit(
    progress: ProgressFn | None,
    stage: Stage,
    message: str,
    percent: int,
    detail: dict[str, Any] | None = None,
) -> None:
    if progress is not None:
        progress(ProgressEvent(stage=stage, message=message, percent=percent, detail=detail or {}))


__all__ = [
    "ProgressEvent",
    "ProgressFn",
    "Stage",
    "analyze",
    "analyze_bytes",
    "document_from_parsed",
]
