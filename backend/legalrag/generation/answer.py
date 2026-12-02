"""The answer pipeline: rewrite → retrieve → abstain or stream an answer → verify its claims.

`answer_events` yields (event, data) pairs; the chat route relays them as Server-Sent Events.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import asdict, dataclass

from legalrag.config import Settings
from legalrag.generation.context import answer_messages, build_sources
from legalrag.generation.llm import LLM, LLMError
from legalrag.generation.rewrite import rewrite_question
from legalrag.retrieval.embedder import Embedder
from legalrag.retrieval.pipeline import retrieve
from legalrag.retrieval.rerank import Reranker
from legalrag.schemas import RetrievalConfig, RetrievalResult, Source, Verification
from legalrag.verify.checker import verify_claims
from legalrag.verify.claims import NOT_FOUND, split_claims, summarize

CLOSEST_ON_ABSTAIN = 3


@dataclass
class AnswerDeps:
    settings: Settings
    embedder: Embedder
    reranker: Reranker
    llm: LLM


@dataclass
class AnswerResult:
    answer: str
    rewritten_query: str | None
    sources: list[Source]
    trace: dict
    verification: Verification
    source_texts: dict[str, str]
    verify_errors: list[str]

    def to_dict(self) -> dict:
        data = asdict(self)
        data["sources"] = [s.model_dump() for s in self.sources]
        data["verification"] = self.verification.model_dump()
        return data


def _should_abstain(result: RetrievalResult, threshold: float) -> bool:
    if not result.chunks:
        return True
    reranked = result.trace.reranked
    return bool(reranked) and reranked[0].score < threshold


def answer_events(
    conn: sqlite3.Connection,
    question: str,
    doc_ids: list[str],
    history: list[dict],
    deps: AnswerDeps,
) -> Iterator[tuple[str, dict]]:
    s = deps.settings
    rewritten = rewrite_question(question, history, deps.llm, s.utility_model)
    result = retrieve(conn, rewritten, doc_ids, RetrievalConfig(), deps.embedder, deps.reranker)
    trace = result.trace.model_dump()
    rewritten_query = rewritten if rewritten != question else None

    if _should_abstain(result, s.abstain_threshold):
        closest = RetrievalResult(chunks=result.chunks[:CLOSEST_ON_ABSTAIN], trace=result.trace)
        sources, _, closest_texts = build_sources(closest, s.context_char_budget)
        verification = summarize([])
        yield "token", {"text": NOT_FOUND}
        yield "sources", {"sources": [x.model_dump() for x in sources]}
        yield "verification", verification.model_dump()
        done = AnswerResult(
            NOT_FOUND, rewritten_query, sources, trace, verification,
            {str(n): t for n, t in closest_texts.items()}, [],
        )
        yield "done", {"result": done.to_dict()}
        return

    sources, context, texts = build_sources(result, s.context_char_budget)
    pieces: list[str] = []
    try:
        for piece in deps.llm.stream(
            answer_messages(question, context, history),
            model=s.answer_model,
            max_tokens=s.max_answer_tokens,
        ):
            pieces.append(piece)
            yield "token", {"text": piece}
    except LLMError as exc:
        yield "error", {"code": exc.code, "message": exc.message}
        return
    answer = "".join(pieces).strip()
    yield "sources", {"sources": [x.model_dump() for x in sources]}

    verify_errors: list[str] = []
    claims = verify_claims(
        split_claims(answer, len(sources)), texts, deps.llm, s.utility_model, verify_errors
    )
    verification = summarize(claims)
    yield "verification", verification.model_dump()
    done = AnswerResult(
        answer, rewritten_query, sources, trace, verification,
        {str(n): t for n, t in texts.items()}, verify_errors,
    )
    yield "done", {"result": done.to_dict()}
