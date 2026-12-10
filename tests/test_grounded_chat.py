"""Grounded chat: retrieved context, citations with offsets, and not-found."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from clauseai.analysis.clauses import split_clauses
from clauseai.config import ModelsConfig
from clauseai.llm.base import Message, Usage
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.models import AnalysisOptions
from clauseai.rag import EmbeddingCache, EmbeddingPipeline, chunk_document
from clauseai.rag.retriever import RetrievalResult, RetrievedChunk, Retriever
from clauseai.rag.store import ChunkStore
from clauseai.services import analyze_bytes
from clauseai.services.chat import (
    NOT_FOUND_TEXT,
    ChatContext,
    Citation,
    build_grounded_context,
    complete_chat,
    resolve_citations,
    stream_chat,
)
from clauseai.storage import Database
from clauseai.storage.models import Analysis, ClauseRow, Document

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
ANALYSIS_ID = "an_ground"
DIMENSIONS = 32


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


def _report():
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    return analyze_bytes(
        text.encode("utf-8"),
        SAMPLE_NDA.name,
        AnalysisOptions(use_llm=False),
        analysis_id=ANALYSIS_ID,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def _router(responses: list[str]) -> LLMRouter:
    models = ModelsConfig.model_validate(
        {
            "providers": {"mock": {"type": "mock"}},
            "tasks": {
                "embeddings": {"provider": "mock", "model": "mock-embed"},
                "chat": {"provider": "mock", "model": "mock-chat"},
            },
        }
    )
    return LLMRouter(
        models,
        providers={"mock": MockProvider(responses=responses)},
        embedders={"mock": MockProvider(dimensions=DIMENSIONS)},
    )


def _store(database: Database, report) -> tuple[ChunkStore, EmbeddingPipeline]:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    with database.transaction() as session:
        session.add(
            Document(
                id="doc_ground",
                filename=SAMPLE_NDA.name,
                sha256="0" * 64,
                size_bytes=len(text),
                mime="text/plain",
                created_at="2026-01-01T00:00:00Z",
            )
        )
        session.flush()
        session.add(
            Analysis(
                id=ANALYSIS_ID,
                document_id="doc_ground",
                status="succeeded",
                created_at="2026-01-01T00:00:00Z",
            )
        )
        session.flush()
        for index, clause in enumerate(report.clauses):
            session.add(
                ClauseRow(
                    id=f"{ANALYSIS_ID}:{clause.id}",
                    analysis_id=ANALYSIS_ID,
                    idx=index,
                    type=clause.type,
                    text=clause.text,
                    char_start=clause.char_start,
                    char_end=clause.char_end,
                )
            )
    store = ChunkStore(database)
    chunks = chunk_document(text, split_clauses(text), analysis_id=ANALYSIS_ID)
    pipeline = EmbeddingPipeline(_router([]), cache=EmbeddingCache())
    store.save_chunks(ANALYSIS_ID, chunks, pipeline.embed_chunks(chunks))
    return store, pipeline


def _retriever(database: Database, report) -> Retriever:
    store, pipeline = _store(database, report)
    return Retriever(store, embeddings=pipeline)


def _chunk(
    chunk_id: str = "an_ground:ck_0007",
    clause_id: str | None = "an_ground:c7",
    text: str = "5. REMEDIES Unlimited liability for any breach.",
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        analysis_id=ANALYSIS_ID,
        clause_id=clause_id,
        section="5. REMEDIES",
        page=1,
        char_start=100,
        char_end=100 + len(text),
        text=text,
        score=0.03,
        sources=("keyword", "vector"),
    )


# --------------------------------------------------------------------------- #
# Citation objects
# --------------------------------------------------------------------------- #


def test_citation_carries_offsets_and_a_label() -> None:
    citation = Citation.from_chunk(_chunk())

    assert citation.chunk_id == "an_ground:ck_0007"
    assert citation.clause_id == "an_ground:c7"
    assert citation.char_start == 100
    assert citation.char_end == 100 + len(_chunk().text)
    assert citation.label == "c7 · 5. REMEDIES · p.1"
    assert citation.as_record()["quote"] == _chunk().text


def test_citation_quote_is_whitespace_normalised_and_bounded() -> None:
    text = "line one\n\nline two\t" + "word " * 80

    citation = Citation.from_chunk(_chunk(text=text), quote_chars=40)

    assert "\n" not in citation.quote
    assert len(citation.quote) <= 40
    assert citation.quote.endswith("…")


def test_citation_label_falls_back_to_the_chunk_id() -> None:
    chunk = _chunk(chunk_id="an_ground:ck_0009", clause_id=None, text="Some text.")
    chunk = RetrievedChunk(
        chunk_id=chunk.chunk_id,
        analysis_id=chunk.analysis_id,
        clause_id=None,
        section=None,
        page=None,
        char_start=None,
        char_end=None,
        text=chunk.text,
        score=0.1,
    )

    assert Citation.from_chunk(chunk).label == "ck_0009"


def test_resolve_citations_accepts_chunk_and_clause_ids() -> None:
    chunks = [_chunk()]

    by_chunk = resolve_citations("See [ck_0007] for the cap.", chunks)
    by_local = resolve_citations("See [ck_0007].", chunks)
    by_clause = resolve_citations("Liability is unlimited [c7].", chunks)
    namespaced = resolve_citations("cf. an_ground:ck_0007", chunks)

    assert [item.chunk_id for item in by_chunk] == ["an_ground:ck_0007"]
    assert [item.chunk_id for item in by_local] == ["an_ground:ck_0007"]
    assert [item.chunk_id for item in by_clause] == ["an_ground:ck_0007"]
    assert [item.chunk_id for item in namespaced] == ["an_ground:ck_0007"]


def test_resolve_citations_ignores_unknown_and_duplicate_ids() -> None:
    chunks = [_chunk()]

    assert resolve_citations("See [c99] and [ck_9999].", chunks) == ()
    assert len(resolve_citations("[c7] and again [c7]", chunks)) == 1
    assert resolve_citations("nothing cited here", chunks) == ()
    assert resolve_citations("[c7]", []) == ()


# --------------------------------------------------------------------------- #
# Grounded context
# --------------------------------------------------------------------------- #


def test_grounded_context_lists_passages_with_locators() -> None:
    report = _report()
    retrieval = RetrievalResult(
        query="liability",
        analysis_id=ANALYSIS_ID,
        chunks=[_chunk()],
        keyword_hits=1,
        vector_hits=1,
    )

    context = build_grounded_context(report, retrieval)

    assert isinstance(context, ChatContext)
    assert "Retrieved passages:" in context.text
    assert "[ck_0007]" in context.text
    assert "clause c7" in context.text
    assert context.chunks_included == ("an_ground:ck_0007",)
    assert context.truncated is False
    assert "Overall risk:" in context.text


def test_grounded_context_drops_passages_over_budget() -> None:
    report = _report()
    chunks = [
        _chunk(chunk_id=f"an_ground:ck_{index:04d}", text="word " * 400)
        for index in range(6)
    ]
    retrieval = RetrievalResult(query="q", analysis_id=ANALYSIS_ID, chunks=chunks)

    context = build_grounded_context(report, retrieval, max_tokens=600)

    assert len(context.chunks_included) < len(chunks)
    assert context.truncated is True


def test_grounded_context_of_an_empty_retrieval_is_the_header() -> None:
    report = _report()

    context = build_grounded_context(
        report, RetrievalResult(query="q", analysis_id=ANALYSIS_ID)
    )

    assert "Retrieved passages" not in context.text
    assert context.chunks_included == ()


# --------------------------------------------------------------------------- #
# Streaming and completion
# --------------------------------------------------------------------------- #


def test_complete_chat_grounds_the_answer_in_a_cited_chunk(database: Database) -> None:
    report = _report()
    retriever = _retriever(database, report)
    router = _router(["Liability is unlimited for any breach [c7]."])

    reply = complete_chat(
        report, [], "What is the liability position?", router=router, retriever=retriever
    )

    assert reply.not_found is False
    assert reply.finish_reason == "stop"
    assert reply.retrieval_mode == "retrieval"
    assert reply.sources
    assert "[c7]" in reply.text
    assert reply.citations == ("c7",)


def test_citation_offsets_slice_the_document(database: Database) -> None:
    report = _report()
    retriever = _retriever(database, report)
    router = _router(["Unlimited liability applies [c7]."])
    source = SAMPLE_NDA.read_text(encoding="utf-8")

    reply = complete_chat(report, [], "liability", router=router, retriever=retriever)

    assert reply.sources
    for citation in reply.sources:
        assert citation.char_start is not None and citation.char_end is not None
        sliced = source[citation.char_start : citation.char_end]
        assert sliced.strip()
        assert citation.quote.startswith(" ".join(sliced.split())[:20])


def test_answer_without_a_citation_is_reported_as_not_found(database: Database) -> None:
    report = _report()
    retriever = _retriever(database, report)
    router = _router(["The contract seems fine to me."])

    reply = complete_chat(
        report, [], "Is the contract fine?", router=router, retriever=retriever
    )

    assert reply.not_found is True
    assert reply.finish_reason == "not_found"
    assert reply.text == NOT_FOUND_TEXT
    assert reply.sources == ()


def test_question_with_no_matching_passage_skips_the_model(database: Database) -> None:
    report = _report()
    store, _ = _store(database, report)
    retriever = Retriever(store)  # keyword only: an unmatched query finds nothing
    provider = MockProvider(responses=["should never be used"])
    router = LLMRouter(
        ModelsConfig.model_validate(
            {
                "providers": {"mock": {"type": "mock"}},
                "tasks": {"chat": {"provider": "mock", "model": "mock-chat"}},
            }
        ),
        providers={"mock": provider},
    )

    reply = complete_chat(
        report,
        [],
        "zqxwv plorptastic nonsense",
        router=router,
        retriever=retriever,
    )

    assert reply.not_found is True
    assert reply.text == NOT_FOUND_TEXT
    assert provider.calls == 0


def test_stream_emits_citations_and_sources(database: Database) -> None:
    report = _report()
    retriever = _retriever(database, report)
    events = list(
        stream_chat(
            report,
            [],
            "liability",
            router=_router(["Unlimited liability [c7]."]),
            retriever=retriever,
        )
    )

    done = events[-1]
    assert done.type == "done"
    assert done.not_found is False
    assert done.citations == ("c7",)
    assert done.sources
    payload = done.to_dict()
    assert payload["sources"]
    assert payload["citations"] == ["c7"]


def test_stream_reports_not_found_without_a_model_call(database: Database) -> None:
    report = _report()
    store, _ = _store(database, report)
    retriever = Retriever(store)  # keyword only
    events = list(
        stream_chat(
            report,
            [],
            "zqxwv nonsense",
            router=_router(["unused"]),
            retriever=retriever,
        )
    )

    assert [event.type for event in events] == ["done"]
    assert events[0].not_found is True
    assert events[0].text == NOT_FOUND_TEXT
    assert events[0].finish_reason == "not_found"


# --------------------------------------------------------------------------- #
# Fallback behaviour without a retriever
# --------------------------------------------------------------------------- #


def test_without_a_retriever_the_full_report_context_is_used() -> None:
    report = _report()
    router = _router(["The indemnity clause is mutual."])

    reply = complete_chat(report, [], "Is the indemnity mutual?", router=router)

    assert reply.text == "The indemnity clause is mutual."
    assert reply.not_found is False
    assert reply.sources == ()
    assert reply.retrieval_mode == "full-context"


def test_without_a_retriever_an_uncited_answer_is_not_rewritten() -> None:
    report = _report()
    router = _router(["I could not find that in this document."])

    reply = complete_chat(report, [], "Anything?", router=router)

    assert reply.not_found is False
    assert reply.text == "I could not find that in this document."


def test_unretrieved_clause_ids_are_not_citable(database: Database) -> None:
    report = _report()
    retriever = _retriever(database, report)

    ranked = retriever.retrieve("liability", report.analysis_id, k=1)
    cited = {str(chunk.clause_id).split(":")[-1] for chunk in ranked.chunks}
    missing = [clause.id for clause in report.clauses if clause.id not in cited]

    assert missing, "the test needs a clause the retriever did not return"
    assert resolve_citations(f"see [{missing[0]}]", ranked.chunks) == ()


def test_history_is_still_trimmed_in_grounded_mode(database: Database) -> None:
    report = _report()
    retriever = _retriever(database, report)
    history = [Message(role="user", content="word " * 900) for _ in range(6)]

    events = list(
        stream_chat(
            report,
            history,
            "liability",
            router=_router(["Unlimited liability [c7]."]),
            retriever=retriever,
            max_history_tokens=100,
        )
    )

    done = events[-1]
    assert done.history_dropped > 0


def test_usage_is_reported_in_grounded_mode(database: Database) -> None:
    report = _report()
    retriever = _retriever(database, report)

    reply = complete_chat(
        report,
        [],
        "liability",
        router=_router(["Unlimited liability [c7]."]),
        retriever=retriever,
    )

    assert isinstance(reply.usage, Usage)
    assert reply.usage.completion_tokens > 0
    assert reply.prompt_version.startswith("v1-")


@pytest.mark.parametrize("question", ["", "   "])
def test_empty_question_is_rejected_before_retrieval(
    database: Database, question: str
) -> None:
    report = _report()
    retriever = _retriever(database, report)

    events = list(
        stream_chat(report, [], question, router=_router(["x"]), retriever=retriever)
    )

    assert len(events) == 1
    assert events[0].type == "error"


def test_chunk_ids_in_the_answer_become_clause_citations(database: Database) -> None:
    report = _report()
    retriever = _retriever(database, report)
    ranked = retriever.retrieve("confidential information", report.analysis_id, k=3)
    chunk = ranked.chunks[0]
    clause_id = (chunk.clause_id or "").split(":")[-1]
    assert clause_id

    reply = complete_chat(
        report,
        [],
        "confidential information",
        router=_router([f"Confidential information lasts five years [{chunk.local_id}]."]),
        retriever=retriever,
    )

    # The model copied the passage id it was shown; the reply still reports the
    # clause id the report and the UI use.
    assert reply.not_found is False
    assert reply.sources[0].chunk_id == chunk.chunk_id
    assert reply.citations == (clause_id,)
