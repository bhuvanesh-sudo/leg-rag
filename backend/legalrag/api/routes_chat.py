"""Chats: create, list, read, delete, and ask a question with a streamed, verified answer."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints

from legalrag.api.app import api_error
from legalrag.api.routes_search import require_ready
from legalrag.chats import (
    add_exchange,
    create_chat,
    delete_chat,
    get_chat,
    list_chats,
    recent_turns,
)
from legalrag.generation.answer import AnswerDeps, answer_events
from legalrag.generation.prompts import PROMPT_VERSION
from legalrag.schemas import Chat, ChatDetail, Source, Verification

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chats", tags=["chats"])

HISTORY_TURNS = 6


class ChatCreate(BaseModel):
    doc_ids: list[str] = Field(min_length=1)


class ChatList(BaseModel):
    chats: list[Chat]


class Ask(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def _chat_or_404(request: Request, chat_id: str) -> ChatDetail:
    with request.app.state.db.session() as conn:
        chat = get_chat(conn, chat_id)
    if chat is None:
        raise api_error(404, "not_found", "Chat not found.")
    return chat


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def relay(state, chat_id: str, question: str, doc_ids: list[str]) -> Iterator[str]:
    """Relay answer events as SSE; save the exchange only once the answer is complete."""
    deps = AnswerDeps(state.settings, state.embedder, state.reranker, state.llm)
    try:
        yield from _relay(state, deps, chat_id, question, doc_ids)
    except Exception:  # noqa: BLE001 - the client must get a readable error, not a cut stream
        logger.exception("Answering failed for chat %s", chat_id)
        yield _sse("error", INTERNAL_ERROR)


INTERNAL_ERROR = {
    "code": "internal_error",
    "message": "Something went wrong while answering. Try again.",
}


def _relay(state, deps: AnswerDeps, chat_id: str, question: str, doc_ids: list[str]):
    with state.db.session() as conn:
        history = recent_turns(conn, chat_id, HISTORY_TURNS)
        for event, data in answer_events(conn, question, doc_ids, history, deps):
            if event == "done":
                r = data["result"]
                with state.db.session() as write:
                    _, assistant = add_exchange(
                        write,
                        chat_id,
                        question,
                        r["answer"],
                        rewritten_query=r["rewritten_query"],
                        sources=[Source(**s) for s in r["sources"]],
                        trace=r["trace"],
                        verification=Verification(**r["verification"]),
                        prompt_version=PROMPT_VERSION,
                    )
                data = {**data, "message_id": assistant.id}
            yield _sse(event, data)


@router.post("", response_model=Chat, status_code=201)
def new_chat(request: Request, body: ChatCreate):
    with request.app.state.db.session() as conn:
        for doc_id in body.doc_ids:
            require_ready(conn, doc_id)
        return create_chat(conn, body.doc_ids)


@router.get("", response_model=ChatList)
def all_chats(request: Request):
    with request.app.state.db.session() as conn:
        return ChatList(chats=list_chats(conn))


@router.get("/{chat_id}", response_model=ChatDetail)
def one_chat(request: Request, chat_id: str):
    return _chat_or_404(request, chat_id)


@router.delete("/{chat_id}", status_code=204)
def remove_chat(request: Request, chat_id: str):
    with request.app.state.db.session() as conn:
        if not delete_chat(conn, chat_id):
            raise api_error(404, "not_found", "Chat not found.")
    return Response(status_code=204)


@router.post("/{chat_id}/messages")
def ask(request: Request, chat_id: str, body: Ask):
    chat = _chat_or_404(request, chat_id)
    with request.app.state.db.session() as conn:
        for doc_id in chat.doc_ids:
            require_ready(conn, doc_id)
    return StreamingResponse(
        relay(request.app.state, chat_id, body.question, chat.doc_ids),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
