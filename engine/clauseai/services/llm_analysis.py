"""LLM analysis stage: single pass, map-reduce fallback, graceful failure.

The stage never decides whether a report exists. It returns narrative text and
coverage, and the pipeline always produces a report even when the model is
missing, malformed, or out of context. Provider fallbacks belong to the router;
schema repair and retries belong to ``llm.structured``. This module only owns
prompt construction, budgeting, and translating model JSON into ``AIAnalysis``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..analysis import clause_for_offset
from ..llm.base import ChatRequest, ChatResult, Message, estimate_tokens
from ..llm.budget import TextUnit, fit_units, pack_units, prompt_budget
from ..llm.router import LLMRouter
from ..llm.structured import generate_structured
from ..models import (
    AIAnalysis,
    AnalysisOptions,
    Clause,
    Concern,
    MissingClause,
    RiskFinding,
    Section,
)
from ..prompts import (
    Prompt,
    PromptRegistry,
    RenderedPrompt,
    default_registry,
    schema_block,
)
from ..security.redaction import Redactor

log = logging.getLogger(__name__)

Strategy = Literal["single_pass", "map_reduce"]
MAX_RETRIES = 1


class ConcernPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    why: str
    action: str
    clause_ids: list[str] = Field(default_factory=list)


class AIAnalysisPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    document_type: str
    executive_summary: str
    top_concerns: list[ConcernPayload]
    negotiation_leverage: str
    red_flags: str
    overall_verdict: str


class SectionPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summary: str
    risks: list[str] = Field(default_factory=list)
    obligations: list[str] = Field(default_factory=list)
    unusual_terms: list[str] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class LlmStageResult:
    ai: AIAnalysis
    strategy: Strategy
    sections_analyzed: int
    chars_analyzed: int
    truncated: bool
    provider: str
    model: str
    prompt_version: str


@dataclass(slots=True)
class _Caller:
    """Wraps router calls and remembers which provider actually answered."""

    router: LLMRouter
    task: str
    provider: str = ""
    model: str = ""

    def __call__(self, request: ChatRequest) -> ChatResult:
        result = self.router.chat(self.task, request)
        self.provider = result.provider
        self.model = result.model
        return result


def run_analysis_stage(
    text: str,
    clauses: Sequence[Clause],
    sections: Sequence[Section],
    findings: Sequence[RiskFinding],
    missing: Sequence[MissingClause],
    options: AnalysisOptions,
    *,
    router: LLMRouter,
    prompts: PromptRegistry | None = None,
) -> LlmStageResult:
    registry = prompts or default_registry()
    prompt_version = registry.version_string()
    try:
        return _run(
            text,
            clauses,
            sections,
            findings,
            missing,
            options,
            router=router,
            registry=registry,
            prompt_version=prompt_version,
        )
    except Exception as exc:  # noqa: BLE001 - the report must survive model failure
        log.warning("LLM analysis failed: %s", exc)
        provider, model = _primary(router, "analysis")
        return LlmStageResult(
            ai=AIAnalysis(status="error", error=f"{type(exc).__name__}: {exc}"),
            strategy="single_pass",
            sections_analyzed=0,
            chars_analyzed=0,
            truncated=False,
            provider=provider,
            model=model,
            prompt_version=prompt_version,
        )


def _run(
    text: str,
    clauses: Sequence[Clause],
    sections: Sequence[Section],
    findings: Sequence[RiskFinding],
    missing: Sequence[MissingClause],
    options: AnalysisOptions,
    *,
    router: LLMRouter,
    registry: PromptRegistry,
    prompt_version: str,
) -> LlmStageResult:
    analysis_prompt = registry.get("analysis")
    schema = AIAnalysisPayload.model_json_schema()
    units = _units(clauses, text)
    redactor = Redactor() if options.redact_pii else None
    if redactor is not None:
        units = [
            TextUnit(id=unit.id, text=redactor.redact(unit.text), section=unit.section)
            for unit in units
        ]
    document_type = _guess_document_type(text)
    task = router.models.task("analysis")

    probe = _render_analysis(
        analysis_prompt,
        schema=schema,
        document_type=document_type,
        findings=findings,
        missing=missing,
        clauses=clauses,
        document="",
    )
    overhead = estimate_tokens(probe.system) + estimate_tokens(probe.user)
    budget = prompt_budget(task.context, task.max_tokens, overhead_tokens=overhead)
    fit = fit_units(units, budget)

    if fit.coverage.complete:
        return _single_pass(
            analysis_prompt,
            schema=schema,
            document_type=document_type,
            findings=findings,
            missing=missing,
            clauses=clauses,
            document=fit.text,
            router=router,
            prompt_version=prompt_version,
            sections_total=len(sections),
            redactor=redactor,
        )

    return _map_reduce(
        analysis_prompt,
        schema=schema,
        document_type=document_type,
        findings=findings,
        missing=missing,
        clauses=clauses,
        units=units,
        text=text,
        sections=sections,
        router=router,
        registry=registry,
        prompt_version=prompt_version,
        redactor=redactor,
    )


def _single_pass(
    prompt: Prompt,
    *,
    schema: Mapping[str, Any],
    document_type: str,
    findings: Sequence[RiskFinding],
    missing: Sequence[MissingClause],
    clauses: Sequence[Clause],
    document: str,
    router: LLMRouter,
    prompt_version: str,
    sections_total: int,
    redactor: Redactor | None = None,
) -> LlmStageResult:
    rendered = _render_analysis(
        prompt,
        schema=schema,
        document_type=document_type,
        findings=findings,
        missing=missing,
        clauses=clauses,
        document=document,
    )
    request = router.build_request(
        "analysis", _redacted_messages(rendered, redactor), response_schema=dict(schema)
    )
    caller = _Caller(router, "analysis")
    outcome = generate_structured(caller, request, schema=schema, max_retries=MAX_RETRIES)
    ai = _restore_ai(_to_ai(outcome), redactor)
    return LlmStageResult(
        ai=ai,
        strategy="single_pass",
        sections_analyzed=sections_total,
        chars_analyzed=sum(len(clause.text) for clause in clauses) if clauses else len(document),
        truncated=False,
        provider=caller.provider or _primary(router, "analysis")[0],
        model=caller.model or _primary(router, "analysis")[1],
        prompt_version=prompt_version,
    )


def _map_reduce(
    analysis_prompt: Prompt,
    *,
    schema: Mapping[str, Any],
    document_type: str,
    findings: Sequence[RiskFinding],
    missing: Sequence[MissingClause],
    clauses: Sequence[Clause],
    units: Sequence[TextUnit],
    text: str,
    sections: Sequence[Section],
    router: LLMRouter,
    registry: PromptRegistry,
    prompt_version: str,
    redactor: Redactor | None = None,
) -> LlmStageResult:
    section_prompt = registry.get("section")
    section_schema = SectionPayload.model_json_schema()
    section_task = router.models.task("section")
    section_probe = section_prompt.render(
        {
            "schema": schema_block(section_schema),
            "section_id": "",
            "section_title": "",
            "section_text": "",
        }
    )
    section_overhead = estimate_tokens(section_probe.system) + estimate_tokens(section_probe.user)
    section_budget = prompt_budget(
        section_task.context,
        section_task.max_tokens,
        overhead_tokens=section_overhead,
    )
    batches = pack_units(units, section_budget)

    briefs: list[str] = []
    failed = 0
    chars_analyzed = 0
    truncated = False
    caller = _Caller(router, "section")

    for index, batch in enumerate(batches, start=1):
        chars_analyzed += sum(
            len(clause.text) for clause in clauses if clause.id in {unit.id for unit in batch.units}
        )
        truncated = truncated or batch.coverage.trimmed
        if not batch.text.strip():
            failed += 1
            continue
        title = batch.units[0].section or "Contract part"
        ids = ", ".join(unit.id for unit in batch.units)
        rendered = section_prompt.render(
            {
                "schema": schema_block(section_schema),
                "section_id": f"part{index}",
                "section_title": title,
                "section_text": batch.text,
            }
        )
        request = router.build_request(
            "section",
            _redacted_messages(rendered, redactor),
            response_schema=dict(section_schema),
        )
        try:
            outcome = generate_structured(
                caller, request, schema=section_schema, max_retries=MAX_RETRIES
            )
            payload = SectionPayload.model_validate(outcome.value) if outcome.ok else None
        except Exception as exc:  # noqa: BLE001 - one bad batch must not end the run
            log.warning("section brief %s failed: %s", index, exc)
            payload = None
        if payload is None:
            failed += 1
            continue
        briefs.append(_format_brief(index, title, ids, payload))

    if not briefs:
        return LlmStageResult(
            ai=AIAnalysis(
                status="error",
                error="no section could be summarised by the local model",
            ),
            strategy="map_reduce",
            sections_analyzed=0,
            chars_analyzed=chars_analyzed,
            truncated=truncated,
            provider=caller.provider or _primary(router, "section")[0],
            model=caller.model or _primary(router, "section")[1],
            prompt_version=prompt_version,
        )

    rendered = _render_analysis(
        analysis_prompt,
        schema=schema,
        document_type=document_type,
        findings=findings,
        missing=missing,
        clauses=clauses,
        document="\n\n".join(briefs),
    )
    request = router.build_request(
        "analysis", _redacted_messages(rendered, redactor), response_schema=dict(schema)
    )
    analysis_caller = _Caller(router, "analysis")
    outcome = generate_structured(analysis_caller, request, schema=schema, max_retries=MAX_RETRIES)
    ai = _restore_ai(_to_ai(outcome), redactor)
    if ai.status == "ok" and failed:
        ai = ai.model_copy(
            update={
                "status": "partial",
                "error": f"{failed} of {len(batches)} contract parts could not be summarised",
            }
        )
    return LlmStageResult(
        ai=ai,
        strategy="map_reduce",
        sections_analyzed=len(briefs),
        chars_analyzed=chars_analyzed,
        truncated=truncated,
        provider=analysis_caller.provider or _primary(router, "analysis")[0],
        model=analysis_caller.model or _primary(router, "analysis")[1],
        prompt_version=prompt_version,
    )


def _render_analysis(
    prompt: Prompt,
    *,
    schema: Mapping[str, Any],
    document_type: str,
    findings: Sequence[RiskFinding],
    missing: Sequence[MissingClause],
    clauses: Sequence[Clause],
    document: str,
) -> RenderedPrompt:
    return prompt.render(
        {
            "schema": schema_block(schema),
            "document_type": document_type,
            "detected_risks": _format_findings(findings, clauses),
            "missing_clauses": _format_missing(missing),
            "document": document,
        }
    )


def _format_findings(findings: Sequence[RiskFinding], clauses: Sequence[Clause]) -> str:
    if not findings:
        return "(no rule findings)"
    lines: list[str] = []
    for finding in findings:
        clause = clause_for_offset(list(clauses), finding.evidence.char_start)
        reference = clause.id if clause else "unknown"
        lines.append(
            f"- [{reference}] {finding.name} "
            f"({finding.severity.value}, confidence {finding.confidence:.2f})"
        )
    return "\n".join(lines)


def _format_missing(missing: Sequence[MissingClause]) -> str:
    if not missing:
        return "(none)"
    return "\n".join(
        f"- [{item.id}] {item.name} ({item.importance.value}): {item.rationale}" for item in missing
    )


def _format_brief(index: int, title: str, ids: str, payload: SectionPayload) -> str:
    lines = [f"Part {index} - {title} ({ids})", payload.summary.strip()]
    for label, values in (
        ("Risks", payload.risks),
        ("Obligations", payload.obligations),
        ("Unusual terms", payload.unusual_terms),
    ):
        if values:
            lines.append(f"{label}: " + "; ".join(value.strip() for value in values))
    return "\n".join(line for line in lines if line)


def _to_ai(outcome: Any) -> AIAnalysis:
    if not outcome.ok or outcome.value is None:
        issues = "; ".join(outcome.issues[:3]) or "the model returned no JSON"
        return AIAnalysis(
            status="error",
            error=f"model output could not be validated: {issues}",
        )
    try:
        payload = AIAnalysisPayload.model_validate(outcome.value)
    except ValidationError as exc:
        return AIAnalysis(status="error", error=f"model payload was invalid: {exc}")
    return AIAnalysis(
        status="ok",
        document_type=payload.document_type,
        executive_summary=payload.executive_summary,
        top_concerns=[
            Concern(
                name=item.name,
                why=item.why,
                action=item.action,
                clause_ids=item.clause_ids,
            )
            for item in payload.top_concerns
        ],
        negotiation_leverage=payload.negotiation_leverage,
        red_flags=payload.red_flags,
        overall_verdict=payload.overall_verdict,
    )


def _redacted_messages(rendered: RenderedPrompt, redactor: Redactor | None) -> list[Message]:
    messages = rendered.messages()
    if redactor is None:
        return messages
    return [
        message.model_copy(update={"content": redactor.redact(message.content)})
        for message in messages
    ]


def _restore_ai(ai: Any, redactor: Redactor | None) -> Any:
    if redactor is None:
        return ai
    return ai.model_copy(
        update={
            "executive_summary": redactor.restore(ai.executive_summary),
            "negotiation_leverage": redactor.restore(ai.negotiation_leverage),
            "red_flags": redactor.restore(ai.red_flags),
            "overall_verdict": redactor.restore(ai.overall_verdict),
            "error": redactor.restore(ai.error) if ai.error else ai.error,
            "top_concerns": [
                concern.model_copy(
                    update={
                        "name": redactor.restore(concern.name),
                        "why": redactor.restore(concern.why),
                        "action": redactor.restore(concern.action),
                    }
                )
                for concern in ai.top_concerns
            ],
        }
    )


def _units(clauses: Sequence[Clause], text: str) -> list[TextUnit]:
    if clauses:
        return [
            TextUnit(id=clause.id, text=f"[{clause.id}] {clause.text}", section=clause.section)
            for clause in clauses
        ]
    return [TextUnit(id="c1", text=text)]


def _guess_document_type(text: str) -> str:
    lowered = text.lower()
    for needle, label in (
        ("non-disclosure", "nda"),
        ("confidentiality agreement", "nda"),
        ("employment", "employment"),
        ("lease", "lease"),
        ("licen", "license"),
        ("purchase", "sale"),
        ("loan", "loan"),
        ("service", "services"),
    ):
        if needle in lowered:
            return label
    return "contract"


def _primary(router: LLMRouter, task: str) -> tuple[str, str]:
    try:
        provider, config = router.for_task(task)
    except Exception:  # noqa: BLE001 - error reporting must not raise again
        return "unknown", "unknown"
    return provider.name, config.model


__all__ = [
    "AIAnalysisPayload",
    "ConcernPayload",
    "LlmStageResult",
    "SectionPayload",
    "run_analysis_stage",
]
