"""Grounded chat over a finished report, with streaming, retrieval, and citations.

Two context builders share one prompt contract:

* ``build_report_context`` packs the report summary, findings, and whole clauses
  until the chat task's window is full. It stays the fallback when no retriever
  is configured, and is what milestone M2 shipped.
* ``build_grounded_context`` sends the passages a :class:`clauseai.rag.Retriever`
  selected for this question, each with its clause id and section, so an answer
  can be traced back to exact character offsets.

With a retriever, an answer that cites nothing is reported as not found instead
of being passed off as grounded, and a question with no matching passage is
answered without calling the model at all.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Literal

from ..llm.base import Message, Usage, estimate_tokens
from ..llm.budget import TextUnit, fit_units, prompt_budget
from ..llm.router import LLMRouter
from ..models import Report, Severity
from ..prompts import PromptRegistry, default_registry
from ..rag.retriever import DEFAULT_TOP_K, RetrievalResult, RetrievedChunk, Retriever

MAX_HISTORY_TOKENS = 1500
MAX_CONTEXT_TOKENS = 4000
MAX_RISK_LINES = 50
MAX_MISSING_LINES = 20
HISTORY_OVERHEAD_TOKENS = 4
RETRIEVAL_TOP_K = DEFAULT_TOP_K
NOT_FOUND_TEXT = "I could not find that in this document."
CITATION_QUOTE_CHARS = 200

ChatEventType = Literal["token", "usage", "done", "error"]


@dataclass(frozen=True, slots=True)
class Citation:
    """A retrieved passage an answer relies on, with exact document offsets."""

    chunk_id: str
    clause_id: str | None
    section: str | None
    page: int | None
    char_start: int | None
    char_end: int | None
    quote: str
    label: str

    @classmethod
    def from_chunk(cls, chunk: RetrievedChunk, *, quote_chars: int = CITATION_QUOTE_CHARS) -> Citation:
        quote = " ".join(chunk.text.split())
        if len(quote) > quote_chars:
            quote = quote[: quote_chars - 1].rstrip() + "…"
        parts: list[str] = []
        if chunk.clause_id:
            parts.append(chunk.clause_id.split(":")[-1])
        if chunk.section:
            parts.append(chunk.section)
        if chunk.page is not None:
            parts.append(f"p.{chunk.page}")
        return cls(
            chunk_id=chunk.chunk_id,
            clause_id=chunk.clause_id,
            section=chunk.section,
            page=chunk.page,
            char_start=chunk.char_start,
            char_end=chunk.char_end,
            quote=quote,
            label=" · ".join(parts) if parts else chunk.local_id,
        )

    def as_record(self) -> dict[str, object]:
        return {
            "chunk_id": self.chunk_id,
            "clause_id": self.clause_id,
            "section": self.section,
            "page": self.page,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "quote": self.quote,
            "label": self.label,
        }


@dataclass(frozen=True, slots=True)
class ChatEvent:
    type: ChatEventType
    text: str = ""
    usage: Usage | None = None
    error: str | None = None
    finish_reason: str | None = None
    citations: tuple[str, ...] = ()
    sources: tuple[Citation, ...] = ()
    not_found: bool = False
    context_truncated: bool = False
    history_dropped: int = 0

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {"type": self.type}
        if self.text:
            payload["text"] = self.text
        if self.usage is not None:
            payload["usage"] = self.usage.model_dump()
        if self.error:
            payload["error"] = self.error
        if self.finish_reason:
            payload["finish_reason"] = self.finish_reason
        if self.citations:
            payload["citations"] = list(self.citations)
        if self.sources:
            payload["sources"] = [source.as_record() for source in self.sources]
        if self.not_found:
            payload["not_found"] = True
        if self.context_truncated:
            payload["context_truncated"] = True
        if self.history_dropped:
            payload["history_dropped"] = self.history_dropped
        return payload


@dataclass(frozen=True, slots=True)
class ChatContext:
    text: str
    tokens: int
    clauses_included: tuple[str, ...]
    truncated: bool
    chunks_included: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ChatReply:
    text: str
    usage: Usage
    finish_reason: str
    citations: tuple[str, ...]
    context_truncated: bool
    history_dropped: int
    prompt_version: str
    provider: str
    model: str
    duration_ms: int
    sources: tuple[Citation, ...] = ()
    not_found: bool = False
    retrieval_mode: str | None = None


def build_report_context(report: Report, *, max_tokens: int = MAX_CONTEXT_TOKENS) -> ChatContext:
    """Render the report summary plus whole clauses up to ``max_tokens``."""
    lines = [
        f"Document: {report.document.filename}",
        f"Document type: {report.ai_analysis.document_type}",
        f"Overall risk: {report.risk_score.level} ({report.risk_score.overall}/100)",
        f"Findings: {_counts_line(report)}",
        "",
        "Rule findings:",
    ]
    for risk in report.risks[:MAX_RISK_LINES]:
        clause = _clause_reference(report, risk.evidence.char_start)
        lines.append(
            f"- {risk.name} [{risk.severity.value}] "
            f"(clause {clause or 'unknown'}): {risk.explanation}"
        )
    if not report.risks:
        lines.append("- none")

    lines.extend(["", "Missing protections:"])
    for item in report.missing_clauses[:MAX_MISSING_LINES]:
        lines.append(f"- {item.name} [{item.importance.value}]: {item.rationale}")
    if not report.missing_clauses:
        lines.append("- none")

    header = "\n".join(lines)
    header_tokens = estimate_tokens(header)
    clause_budget = max(0, max_tokens - header_tokens - 32)

    units = [
        TextUnit(id=clause.id, text=f"[{clause.id}] {clause.text}", section=clause.section)
        for clause in report.clauses
    ]
    fit = fit_units(units, clause_budget) if units and clause_budget > 0 else None

    parts = [header]
    if fit is not None and fit.text:
        parts.extend(["", "Contract clauses:", fit.text])
    text = "\n".join(parts)
    included = tuple(unit.id for unit in fit.units) if fit is not None else ()
    truncated = bool(units) if fit is None else not fit.coverage.complete or fit.coverage.trimmed
    return ChatContext(
        text=text,
        tokens=estimate_tokens(text),
        clauses_included=included,
        truncated=truncated,
    )


def build_grounded_context(
    report: Report,
    retrieval: RetrievalResult,
    *,
    max_tokens: int = MAX_CONTEXT_TOKENS,
    max_chunks: int | None = None,
) -> ChatContext:
    """Render the retrieved passages for one question, best first.

    The report header still goes in: it tells the model what the document is and
    how risky it is, which keeps answers consistent with the report. Passages
    that do not fit the budget are dropped from the end of the ranking.
    """
    header = _report_header(report)
    header_tokens = estimate_tokens(header)
    budget = max(0, max_tokens - header_tokens - 48)

    included: list[RetrievedChunk] = []
    blocks: list[str] = []
    used = 0
    for chunk in retrieval.chunks:
        if max_chunks is not None and len(included) >= max_chunks:
            break
        locator: list[str] = []
        if chunk.clause_id:
            locator.append(f"clause {chunk.clause_id.split(':')[-1]}")
        if chunk.section:
            locator.append(chunk.section)
        if chunk.page is not None:
            locator.append(f"page {chunk.page}")
        label = ", ".join(locator) if locator else f"chunk {chunk.local_id}"
        block = f"[{chunk.local_id}] ({label})\n{chunk.text.strip()}"
        cost = estimate_tokens(block) + 4
        if included and used + cost > budget:
            break
        included.append(chunk)
        blocks.append(block)
        used += cost

    parts = [header]
    if blocks:
        parts.extend(["", "Retrieved passages:", "", "\n\n".join(blocks)])
    text = "\n".join(parts)
    return ChatContext(
        text=text,
        tokens=estimate_tokens(text),
        clauses_included=(),
        truncated=len(included) < len(retrieval.chunks),
        chunks_included=tuple(chunk.chunk_id for chunk in included),
    )


def resolve_citations(
    text: str, chunks: Sequence[RetrievedChunk]
) -> tuple[Citation, ...]:
    """Map the ids an answer cites back to the retrieved passages.

    A model may cite ``[ck_0003]`` (the passage id it was shown) or ``[c3]``
    (the clause id the passage belongs to). Both resolve, and only passages that
    were actually retrieved can be cited.
    """
    if not chunks:
        return ()
    by_chunk: dict[str, RetrievedChunk] = {}
    by_clause: dict[str, RetrievedChunk] = {}
    for candidate in chunks:
        by_chunk[candidate.chunk_id] = candidate
        by_chunk[candidate.local_id] = candidate
        if candidate.clause_id:
            by_clause[candidate.clause_id] = candidate
            by_clause[candidate.clause_id.split(":")[-1]] = candidate

    found: list[Citation] = []
    seen: set[str] = set()
    for raw in text.replace("[", " ").replace("]", " ").replace(",", " ").split():
        token = raw.strip(".,;:()\"'*").lower()
        chunk: RetrievedChunk | None = (
            by_chunk.get(token) or by_clause.get(token) or by_chunk.get(token.lstrip(":"))
        )
        if chunk is None or chunk.chunk_id in seen:
            continue
        seen.add(chunk.chunk_id)
        found.append(Citation.from_chunk(chunk))
    return tuple(found)


def _report_header(report: Report) -> str:
    lines = [
        f"Document: {report.document.filename}",
        f"Document type: {report.ai_analysis.document_type}",
        f"Overall risk: {report.risk_score.level} ({report.risk_score.overall}/100)",
        f"Findings: {_counts_line(report)}",
    ]
    return "\n".join(lines)


def truncate_history(
    history: Sequence[Message], *, max_tokens: int = MAX_HISTORY_TOKENS
) -> tuple[list[Message], int]:
    """Keep the newest turns that fit, dropping oldest first.

    A single newest turn larger than the whole budget is shortened rather than
    dropped: losing the user's actual question is worse than losing detail.
    """
    if max_tokens <= 0:
        return [], len(history)

    kept: list[Message] = []
    used = 0
    for message in reversed(history):
        cost = estimate_tokens(message.content) + HISTORY_OVERHEAD_TOKENS
        if used + cost <= max_tokens:
            kept.append(message)
            used += cost
            continue
        if not kept:
            budget_chars = max(1, (max_tokens - HISTORY_OVERHEAD_TOKENS) * 4)
            trimmed = message.content[:budget_chars].rstrip() + "…"
            kept.append(message.model_copy(update={"content": trimmed}))
        break

    kept.reverse()
    return kept, len(history) - len(kept)


def stream_chat(
    report: Report,
    history: Sequence[Message],
    question: str,
    *,
    router: LLMRouter,
    prompts: PromptRegistry | None = None,
    max_history_tokens: int = MAX_HISTORY_TOKENS,
    context_tokens: int | None = None,
    stop: Callable[[], bool] | None = None,
    retriever: Retriever | None = None,
    top_k: int = RETRIEVAL_TOP_K,
) -> Iterator[ChatEvent]:
    """Stream an answer. The caller can stop between any two tokens.

    With ``retriever`` the answer is grounded in the passages it selects, and a
    question that matches nothing is answered with :data:`NOT_FOUND_TEXT`
    without calling the model.
    """
    if not question.strip():
        yield ChatEvent(type="error", error="question is empty")
        return

    retrieval: RetrievalResult | None = None
    if retriever is not None:
        retrieval = retriever.retrieve(question, report.analysis_id, k=top_k)
        if not retrieval.chunks:
            yield ChatEvent(
                type="done",
                finish_reason="not_found",
                text=NOT_FOUND_TEXT,
                not_found=True,
            )
            return

    registry = prompts or default_registry()
    prompt = registry.get("chat")
    task = router.models.task("chat")

    probe = prompt.render({"report_context": "", "history": "", "question": ""})
    overhead = estimate_tokens(probe.system) + estimate_tokens(probe.user)
    budget = prompt_budget(task.context, task.max_tokens, overhead_tokens=overhead)

    question_tokens = estimate_tokens(question)
    available = max(1, budget - question_tokens)
    history_budget = min(max_history_tokens, max(1, available // 4))
    trimmed_history, dropped = truncate_history(history, max_tokens=history_budget)
    context_budget = (
        min(MAX_CONTEXT_TOKENS, max(1, available - history_budget))
        if context_tokens is None
        else context_tokens
    )
    if retrieval is not None:
        context = build_grounded_context(report, retrieval, max_tokens=context_budget)
    else:
        context = build_report_context(report, max_tokens=context_budget)

    rendered = prompt.render(
        {
            "report_context": context.text,
            "history": _history_text(trimmed_history),
            "question": question.strip(),
        }
    )
    request = router.build_request(
        "chat",
        rendered.messages(),
        stop=["\nUser:", "\nAssistant:"],
    )

    answer: list[str] = []
    usage = Usage()
    for event in router.stream("chat", request):
        if stop is not None and stop():
            yield ChatEvent(
                type="done",
                finish_reason="stopped",
                text="".join(answer),
                context_truncated=context.truncated,
                history_dropped=dropped,
            )
            return
        if event.type == "token":
            chunk = event.text or ""
            answer.append(chunk)
            yield ChatEvent(type="token", text=chunk)
        elif event.type == "usage" and event.usage is not None:
            usage = event.usage
            yield ChatEvent(type="usage", usage=usage)
        elif event.type == "error":
            yield ChatEvent(
                type="error",
                error=event.error or "model stream failed",
                text="".join(answer),
                context_truncated=context.truncated,
                history_dropped=dropped,
            )
            return
        elif event.type == "done":
            text = "".join(answer)
            sources, not_found, text = _finalise(text, retrieval)
            yield ChatEvent(
                type="done",
                finish_reason="not_found" if not_found else "stop",
                usage=usage,
                citations=_citations(text, report, sources),
                sources=sources,
                not_found=not_found,
                text=text,
                context_truncated=context.truncated,
                history_dropped=dropped,
            )
            return

    text = "".join(answer)
    sources, not_found, text = _finalise(text, retrieval)
    yield ChatEvent(
        type="done",
        finish_reason="not_found" if not_found else "stop",
        usage=usage,
        citations=_citations(text, report, sources),
        sources=sources,
        not_found=not_found,
        text=text,
        context_truncated=context.truncated,
        history_dropped=dropped,
    )


def complete_chat(
    report: Report,
    history: Sequence[Message],
    question: str,
    *,
    router: LLMRouter,
    prompts: PromptRegistry | None = None,
    max_history_tokens: int = MAX_HISTORY_TOKENS,
    stop: Callable[[], bool] | None = None,
    retriever: Retriever | None = None,
    top_k: int = RETRIEVAL_TOP_K,
) -> ChatReply:
    """Consume the stream and return the final answer with provenance."""
    started = time.perf_counter()
    text: list[str] = []
    usage = Usage()
    finish_reason = "stop"
    citations: tuple[str, ...] = ()
    sources: tuple[Citation, ...] = ()
    context_truncated = False
    dropped = 0
    error: str | None = None
    not_found = False

    registry = prompts or default_registry()
    for event in stream_chat(
        report,
        history,
        question,
        router=router,
        prompts=registry,
        max_history_tokens=max_history_tokens,
        stop=stop,
        retriever=retriever,
        top_k=top_k,
    ):
        if event.type == "token":
            text.append(event.text)
        elif event.type == "usage" and event.usage is not None:
            usage = event.usage
        elif event.type == "done":
            finish_reason = event.finish_reason or "stop"
            citations = event.citations
            sources = event.sources
            not_found = event.not_found
            if not_found and event.text:
                # The stream already emitted the ungrounded answer; the reply
                # must show the fixed not-found message instead.
                text = [event.text]
            context_truncated = event.context_truncated
            dropped = event.history_dropped
            if event.usage is not None:
                usage = event.usage
        elif event.type == "error":
            error = event.error
            finish_reason = "error"

    provider, model = _provenance(router)
    return ChatReply(
        text="".join(text),
        usage=usage,
        finish_reason=finish_reason if error is None else "error",
        citations=citations,
        context_truncated=context_truncated,
        history_dropped=dropped,
        prompt_version=registry.version_string(),
        provider=provider,
        model=model,
        duration_ms=int((time.perf_counter() - started) * 1000),
        sources=sources,
        not_found=not_found,
        retrieval_mode=_retrieval_mode(retriever),
    )


def extract_citations(text: str, report: Report) -> tuple[str, ...]:
    """Return known clause ids cited as ``[c3]`` or plain ``c3``."""
    known = {clause.id for clause in report.clauses}
    found: list[str] = []
    for token in text.replace("[", " ").replace("]", " ").split():
        candidate = token.strip(".,;:()").lower()
        if candidate in known and candidate not in found:
            found.append(candidate)
    return tuple(found)


def answer_citations(reply: ChatReply, report: Report) -> tuple[str, ...]:
    """Clause ids to report for an answer.

    A retrieval-grounded reply already carries resolved citations. A
    full-context turn (the CLI, MCP, and skill ask without a retriever) has none,
    so the answer text is the only signal: read the ids it names and drop any
    that are not real clauses in this report.
    """
    if reply.citations:
        return reply.citations
    return extract_citations(reply.text, report)


def _citations(
    text: str, report: Report, sources: Sequence[Citation]
) -> tuple[str, ...]:
    """Clause ids an answer cites, whichever id form the model wrote.

    A model may copy the passage id it was shown (``ck_0004``) instead of the
    clause id the report uses, so resolved sources are folded in. The result is
    always report-level clause ids, which is what a thread stores and a UI
    highlights.
    """
    found = list(extract_citations(text, report))
    for citation in sources:
        clause_id = (citation.clause_id or "").split(":")[-1]
        if clause_id and clause_id not in found:
            found.append(clause_id)
    return tuple(found)


def _finalise(
    text: str, retrieval: RetrievalResult | None
) -> tuple[tuple[Citation, ...], bool, str]:
    """Resolve citations and enforce the not-found contract.

    Only a grounded turn can be reported as not found: without a retriever the
    whole report is the context, so silence is the model's answer, not evidence
    of a missing passage.
    """
    if retrieval is None:
        return (), False, text
    sources = resolve_citations(text, retrieval.chunks)
    if sources:
        return sources, False, text
    if text.strip() == NOT_FOUND_TEXT:
        return (), True, text.strip()
    return (), True, NOT_FOUND_TEXT


def _retrieval_mode(retriever: Retriever | None) -> str | None:
    return "retrieval" if retriever is not None else "full-context"


def _history_text(history: Sequence[Message]) -> str:
    if not history:
        return "(no previous messages)"
    lines: list[str] = []
    for message in history:
        role = "User" if message.role == "user" else "Assistant"
        lines.append(f"{role}: {message.content}")
    return "\n".join(lines)


def _counts_line(report: Report) -> str:
    counts = report.risk_score.counts
    return (
        ", ".join(
            f"{counts[severity]} {severity.value}"
            for severity in (
                Severity.critical,
                Severity.high,
                Severity.medium,
                Severity.low,
            )
            if counts[severity]
        )
        or "none"
    )


def _clause_reference(report: Report, offset: int) -> str | None:
    for clause in report.clauses:
        if clause.char_start <= offset < clause.char_end:
            return clause.id
    return None


def _provenance(router: LLMRouter) -> tuple[str, str]:
    try:
        provider, config = router.for_task("chat")
    except Exception:  # noqa: BLE001 - reporting must not fail the reply
        return "unknown", "unknown"
    return provider.name, config.model


__all__ = [
    "CITATION_QUOTE_CHARS",
    "ChatContext",
    "ChatEvent",
    "ChatReply",
    "Citation",
    "NOT_FOUND_TEXT",
    "RETRIEVAL_TOP_K",
    "build_grounded_context",
    "build_report_context",
    "complete_chat",
    "answer_citations",
    "extract_citations",
    "resolve_citations",
    "stream_chat",
    "truncate_history",
]
