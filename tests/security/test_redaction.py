"""Optional PII redaction: reversible map, prompt placeholders, restore."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.config import load_settings
from clauseai.llm.router import LLMRouter
from clauseai.llm.structured import StructuredOutcome
from clauseai.models import AnalysisOptions
from clauseai.security.redaction import Redactor, redact_text
from clauseai.services.llm_analysis import run_analysis_stage

ROOT = Path(__file__).resolve().parents[2]

DOCUMENT = (
    "Contact ana@example.com or call 415-555-0134. "
    "SSN 123-45-6789. Account 123456789012. "
    "The receiving party accepts unlimited liability."
)


def test_all_four_kinds_are_redacted_and_restored() -> None:
    redactor = Redactor()
    redacted = redactor.redact(DOCUMENT)

    assert "ana@example.com" not in redacted
    assert "415-555-0134" not in redacted
    assert "123-45-6789" not in redacted
    assert "123456789012" not in redacted
    assert "[EMAIL_1]" in redacted
    assert "[PHONE_1]" in redacted
    assert "[SSN_1]" in redacted
    assert "[ACCOUNT_1]" in redacted
    assert redactor.restore(redacted) == DOCUMENT


def test_placeholders_are_stable_within_one_request() -> None:
    redactor = Redactor()
    first = redactor.redact("write to ana@example.com")
    second = redactor.redact("ana@example.com again")

    assert "[EMAIL_1]" in first
    assert "[EMAIL_1]" in second
    assert redactor.mapping == {"[EMAIL_1]": "ana@example.com"}


def test_redact_text_returns_a_reversible_map() -> None:
    redacted, mapping = redact_text("Call 415-555-0134")

    assert mapping == {"[PHONE_1]": "415-555-0134"}
    assert Redactor(mapping=dict(mapping)).restore(redacted) == "Call 415-555-0134"


def test_prompt_contains_placeholders_and_answer_is_restored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[list[object]] = []

    def fake_generate(caller: object, request: object, *, schema: object, max_retries: int):
        _ = caller, schema, max_retries
        captured.append(list(getattr(request, "messages", [])))
        return StructuredOutcome(
            value={
                "document_type": "nda",
                "executive_summary": "Write to [EMAIL_1] before signing.",
                "top_concerns": [
                    {
                        "name": "Unlimited liability",
                        "why": "The clause exposes [ACCOUNT_1].",
                        "action": "Cap it.",
                        "clause_ids": ["c1"],
                    }
                ],
                "negotiation_leverage": "Ask [PHONE_1] for a cap.",
                "red_flags": "SSN [SSN_1] is exposed.",
                "overall_verdict": "Negotiate.",
            },
            status="ok",
            attempts=1,
        )

    monkeypatch.setattr(
        "clauseai.services.llm_analysis.generate_structured", fake_generate
    )
    router = LLMRouter(load_settings(ROOT).models)

    result = run_analysis_stage(
        DOCUMENT,
        [],
        [],
        [],
        [],
        AnalysisOptions(use_llm=True, redact_pii=True),
        router=router,
    )

    prompt = "\n".join(
        getattr(message, "content", "") for message in captured[0]
    )
    assert "ana@example.com" not in prompt
    assert "415-555-0134" not in prompt
    assert "123-45-6789" not in prompt
    assert "123456789012" not in prompt
    assert "[EMAIL_1]" in prompt

    assert result.ai.executive_summary == "Write to ana@example.com before signing."
    assert result.ai.top_concerns[0].why == "The clause exposes 123456789012."
    assert result.ai.negotiation_leverage == "Ask 415-555-0134 for a cap."
    assert result.ai.red_flags == "SSN 123-45-6789 is exposed."


def test_redaction_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[object]] = []

    def fake_generate(caller: object, request: object, *, schema: object, max_retries: int):
        _ = caller, schema, max_retries
        captured.append(list(getattr(request, "messages", [])))
        return StructuredOutcome(
            value={
                "document_type": "nda",
                "executive_summary": "ok",
                "top_concerns": [],
                "negotiation_leverage": "",
                "red_flags": "",
                "overall_verdict": "",
            },
            status="ok",
            attempts=1,
        )

    monkeypatch.setattr(
        "clauseai.services.llm_analysis.generate_structured", fake_generate
    )
    router = LLMRouter(load_settings(ROOT).models)

    run_analysis_stage(
        DOCUMENT,
        [],
        [],
        [],
        [],
        AnalysisOptions(use_llm=True),
        router=router,
    )

    prompt = "\n".join(getattr(message, "content", "") for message in captured[0])
    assert "ana@example.com" in prompt
