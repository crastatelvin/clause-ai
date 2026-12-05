"""Chat service: context packing, history limits, streaming, and stopping."""

from __future__ import annotations

from pathlib import Path

from clauseai.config import ModelsConfig
from clauseai.llm.base import Message
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.models import AnalysisOptions, Report
from clauseai.services import (
    analyze_bytes,
    build_report_context,
    complete_chat,
    stream_chat,
    truncate_history,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
CHAT_SOURCE = ROOT / "engine" / "clauseai" / "services" / "chat.py"


def _router(
    *, mode: str = "ok", responses: list[str] | None = None
) -> tuple[LLMRouter, MockProvider]:
    provider = MockProvider(mode=mode, responses=responses)  # type: ignore[arg-type]
    models = ModelsConfig.model_validate(
        {
            "providers": {"mock": {"type": "mock", "enabled": True}},
            "tasks": {
                "analysis": {"provider": "mock", "model": "mock-model"},
                "section": {"provider": "mock", "model": "mock-small"},
                "chat": {
                    "provider": "mock",
                    "model": "mock-model",
                    "context": 8192,
                    "max_tokens": 600,
                },
                "embeddings": {"provider": "mock", "model": "mock-model"},
            },
        }
    )
    return LLMRouter(models, providers={"mock": provider}, embedders={"mock": provider}), provider


def _report(*, use_llm: bool = False) -> Report:
    router, _ = _router()
    return analyze_bytes(
        SAMPLE_NDA.read_bytes(),
        SAMPLE_NDA.name,
        AnalysisOptions(use_llm=use_llm),
        router=router if use_llm else None,
        analysis_id="an_chat",
    )


def test_report_context_carries_summary_risks_and_clauses() -> None:
    report = _report()
    context = build_report_context(report)

    assert "Overall risk: CRITICAL" in context.text
    assert "Unlimited Liability" in context.text
    assert "Limitation of Liability Cap" in context.text
    assert "[c1]" in context.text
    assert context.clauses_included
    assert context.truncated is False
    assert context.tokens > 0


def test_context_packing_drops_whole_clauses_and_reports_truncation() -> None:
    contract = "\n\n".join(
        f"{number}. LIABILITY\n" + "The provider accepts unlimited liability for all claims. " * 20
        for number in range(1, 25)
    )
    report = analyze_bytes(contract.encode(), "long.txt", AnalysisOptions(use_llm=False))

    full = build_report_context(report, max_tokens=4000)
    small = build_report_context(report, max_tokens=300)

    assert len(small.clauses_included) < len(full.clauses_included)
    assert small.truncated is True
    assert small.tokens < 4000
    for clause_id in small.clauses_included:
        assert f"[{clause_id}]" in small.text


def test_truncate_history_keeps_the_newest_turns() -> None:
    history = [
        Message(
            role="user" if index % 2 == 0 else "assistant", content=f"turn {index} " + "x" * 400
        )
        for index in range(20)
    ]

    kept, dropped = truncate_history(history, max_tokens=300)

    assert dropped > 0
    assert kept[-1] == history[-1]
    assert kept[0] != history[0]
    assert dropped + len(kept) == len(history)


def test_oversized_newest_turn_is_trimmed_not_dropped() -> None:
    history = [Message(role="user", content="question " + "y" * 2000)]

    kept, dropped = truncate_history(history, max_tokens=50)

    assert dropped == 0
    assert kept[0].content.endswith("…")
    assert len(kept[0].content) < len(history[0].content)


def test_stream_yields_tokens_usage_and_done() -> None:
    report = _report()
    router, _ = _router()

    events = list(
        stream_chat(
            report,
            [Message(role="user", content="What is the liability position?")],
            "What is the liability position?",
            router=router,
        )
    )

    kinds = [event.type for event in events]
    assert "token" in kinds
    assert kinds[-1] == "done"
    assert any(event.type == "usage" for event in events)
    text = "".join(event.text for event in events if event.type == "token")
    assert text
    assert events[-1].finish_reason == "stop"
    assert events[-1].usage is not None
    assert events[-1].usage.completion_tokens is not None


def test_stream_can_be_stopped_mid_answer() -> None:
    report = _report()
    router, _ = _router()
    calls = 0

    def stop() -> bool:
        nonlocal calls
        calls += 1
        return calls > 1

    events = list(stream_chat(report, [], "Summarise the risks.", router=router, stop=stop))

    assert events[-1].type == "done"
    assert events[-1].finish_reason == "stopped"
    assert len([event for event in events if event.type == "token"]) == 1


def test_complete_chat_extracts_citations_and_provenance() -> None:
    report = _report()
    router, _ = _router(responses=["The cap appears in [c6] of the agreement."])

    reply = complete_chat(report, [], "Where is the cap?", router=router)

    assert "[c6]" in reply.text
    assert reply.citations == ("c6",)
    assert reply.finish_reason == "stop"
    assert reply.provider == "mock"
    assert reply.model == "mock-model"
    assert reply.prompt_version.startswith("v1-")
    assert reply.usage.completion_tokens


def test_history_truncation_is_reported() -> None:
    report = _report()
    router, _ = _router()
    history = [
        Message(
            role="user" if index % 2 == 0 else "assistant", content=f"turn {index} " + "z" * 600
        )
        for index in range(40)
    ]

    reply = complete_chat(report, history, "And the termination clause?", router=router)

    assert reply.history_dropped > 0
    assert reply.text


def test_model_failure_is_an_error_event_not_an_exception() -> None:
    report = _report()
    router, _ = _router(mode="unavailable")

    events = list(stream_chat(report, [], "Question?", router=router))

    assert events[-1].type == "error"
    assert events[-1].error
    assert "offline" in events[-1].error or "unavailable" in events[-1].error


def test_empty_question_is_rejected_without_calling_the_model() -> None:
    report = _report()
    router, provider = _router()

    events = list(stream_chat(report, [], "   ", router=router))

    assert len(events) == 1
    assert events[0].type == "error"
    assert provider.calls == 0


def test_chat_source_contains_no_credentials_or_external_urls() -> None:
    source = CHAT_SOURCE.read_text(encoding="utf-8").lower()

    assert "api_key" not in source
    assert "bearer" not in source
    assert "http://" not in source
    assert "https://" not in source
