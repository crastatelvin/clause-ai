"""Grounded chat over a finished report, streamed as server-sent events.

Every answer is grounded in the chunks indexed for this analysis. Two events
matter to a client:

* ``token`` frames stream the model output as it arrives;
* the final ``done`` frame carries ``text``, ``citations``, ``sources``, and
  ``not_found``. When an answer cited none of the retrieved passages it is
  replaced by the fixed not-found message, so ``done.text`` is authoritative
  and is what the thread stores.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter
from fastapi.responses import Response, StreamingResponse
from starlette.concurrency import iterate_in_threadpool

from ...llm.base import Message
from ...rag.embeddings import EmbeddingPipeline
from ...rag.retriever import Retriever
from ...rag.store import ChunkStore
from ...services.chat import stream_chat
from ...storage.repositories import AnalysisRepository, ChatRepository
from ..deps import DatabaseDep, RouterDep
from ..errors import ApiError
from ..schemas import (
    ChatMessageOut,
    ChatRequestIn,
    ChatThreadDetail,
    ChatThreadPage,
    ChatThreadSummary,
)

router = APIRouter(prefix="/analyses", tags=["chat"])

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _sse(event: str, payload: dict[str, Any]) -> str:
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return f"event: {event}\ndata: {data}\n\n"


def _require_report(database: DatabaseDep, analysis_id: str):  # type: ignore[no-untyped-def]
    with database.session() as session:
        repository = AnalysisRepository(session)
        record = repository.get_analysis(analysis_id)
        report = repository.get(analysis_id)
    if record is None:
        raise ApiError(404, "NOT_FOUND", f"Analysis {analysis_id} not found.")
    if report is None:
        raise ApiError(
            409,
            "ANALYSIS_NOT_READY",
            f"Analysis {analysis_id} is {record.status}.",
            details={"status": record.status},
        )
    return report


def build_retriever(database: DatabaseDep, llm: RouterDep) -> Retriever:
    """Retrieval over the chunks indexed for an analysis.

    Built per request because the router holds the configured model and the
    cache is per pipeline, not per process. An analysis without an index simply
    retrieves nothing and chat reports not-found rather than inventing an answer.
    """
    return Retriever(
        ChunkStore(database),
        embeddings=EmbeddingPipeline(llm),
    )


def _title_for(message: str) -> str:
    collapsed = " ".join(message.split())
    return collapsed[:60] + ("…" if len(collapsed) > 60 else "")


@router.post("/{analysis_id}/chat")
def chat(
    analysis_id: str,
    payload: ChatRequestIn,
    database: DatabaseDep,
    llm: RouterDep,
) -> StreamingResponse:
    report = _require_report(database, analysis_id)
    question = payload.message.strip()
    if not question:
        raise ApiError(422, "VALIDATION_ERROR", "Message is empty.")

    with database.transaction() as session:
        chats = ChatRepository(session)
        if payload.thread_id:
            thread = chats.get_thread(payload.thread_id)
            if thread is None:
                raise ApiError(404, "NOT_FOUND", f"Thread {payload.thread_id} not found.")
            if thread.analysis_id != analysis_id:
                raise ApiError(404, "NOT_FOUND", f"Thread {payload.thread_id} not found.")
        else:
            thread = chats.create_thread(
                analysis_id=analysis_id,
                title=_title_for(question),
            )
        history = [
            Message(
                role="assistant" if message.role == "assistant" else "user", content=message.content
            )
            for message in chats.messages(thread.id)
            if message.role in {"user", "assistant"}
        ]
        chats.append_message(thread_id=thread.id, role="user", content=question)
    thread_id = thread.id

    def events() -> Iterator[str]:
        yield _sse(
            "meta",
            {
                "type": "meta",
                "analysis_id": analysis_id,
                "thread_id": thread_id,
            },
        )
        answer: list[str] = []
        final_text: str | None = None
        usage: dict[str, Any] = {}
        error: str | None = None
        citations: list[str] = []
        sources: list[dict[str, Any]] = []
        not_found = False
        finish_reason: str | None = None

        for event in stream_chat(
            report,
            history,
            question,
            router=llm,
            retriever=build_retriever(database, llm),
        ):
            if event.type == "token":
                answer.append(event.text)
                yield _sse("token", {"type": "token", "text": event.text})
            elif event.type == "usage" and event.usage is not None:
                usage = event.usage.model_dump()
                yield _sse("usage", {"type": "usage", "usage": usage})
            elif event.type == "error":
                error = event.error or "model stream failed"
                finish_reason = "error"
                yield _sse("error", {"type": "error", "error": error})
            elif event.type == "done":
                finish_reason = event.finish_reason or "stop"
                citations = list(event.citations)
                sources = [source.as_record() for source in event.sources]
                not_found = event.not_found
                if event.text:
                    final_text = event.text
                if event.usage is not None:
                    usage = event.usage.model_dump()

        # A grounded turn that cited nothing is rewritten to the fixed
        # not-found message at the end of the stream, so persist that instead of
        # the ungrounded tokens the client already saw.
        text = final_text if final_text is not None else "".join(answer)
        if text:
            with database.transaction() as session:
                ChatRepository(session).append_message(
                    thread_id=thread_id,
                    role="assistant",
                    content=text,
                    citations=citations,
                    prompt_tokens=_int(usage.get("prompt_tokens")),
                    completion_tokens=_int(usage.get("completion_tokens")),
                )

        if error is not None:
            yield _sse(
                "error",
                {
                    "type": "error",
                    "error": error,
                    "thread_id": thread_id,
                    "text": text,
                },
            )
            return
        yield _sse(
            "done",
            {
                "type": "done",
                "thread_id": thread_id,
                "finish_reason": finish_reason,
                "citations": citations,
                "sources": sources,
                "not_found": not_found,
                "text": text,
                "usage": usage,
            },
        )

    return StreamingResponse(
        iterate_in_threadpool(events()),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


def _int(value: Any) -> int | None:
    return int(value) if isinstance(value, int) else None


@router.get("/{analysis_id}/threads", response_model=ChatThreadPage)
def list_threads(
    analysis_id: str,
    database: DatabaseDep,
    limit: int = 50,
) -> ChatThreadPage:
    _require_analysis_row(database, analysis_id)
    with database.session() as session:
        threads = ChatRepository(session).list_threads(analysis_id, limit=limit)
    items = [ChatThreadSummary.from_record(thread) for thread in threads]
    return ChatThreadPage(items=items, total=len(items))


@router.get("/{analysis_id}/threads/{thread_id}", response_model=ChatThreadDetail)
def get_thread(
    analysis_id: str,
    thread_id: str,
    database: DatabaseDep,
) -> ChatThreadDetail:
    with database.session() as session:
        chats = ChatRepository(session)
        thread = chats.get_thread(thread_id)
        messages = chats.messages(thread_id) if thread is not None else []
    if thread is None or thread.analysis_id != analysis_id:
        raise ApiError(404, "NOT_FOUND", f"Thread {thread_id} not found.")
    return ChatThreadDetail(
        **ChatThreadSummary.from_record(thread).model_dump(),
        messages=[ChatMessageOut.from_record(message) for message in messages],
    )


@router.delete("/{analysis_id}/threads/{thread_id}", status_code=204)
def delete_thread(
    analysis_id: str,
    thread_id: str,
    database: DatabaseDep,
) -> Response:
    with database.transaction() as session:
        chats = ChatRepository(session)
        thread = chats.get_thread(thread_id)
        if thread is None or thread.analysis_id != analysis_id:
            raise ApiError(404, "NOT_FOUND", f"Thread {thread_id} not found.")
        chats.delete_thread(thread_id)
    return Response(status_code=204)


def _require_analysis_row(database: DatabaseDep, analysis_id: str) -> None:
    with database.session() as session:
        record = AnalysisRepository(session).get_analysis(analysis_id)
    if record is None:
        raise ApiError(404, "NOT_FOUND", f"Analysis {analysis_id} not found.")


__all__ = ["router"]
