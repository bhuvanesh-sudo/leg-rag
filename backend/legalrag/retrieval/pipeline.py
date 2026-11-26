"""The single retrieval entry point used by the API and the eval harness."""

from __future__ import annotations

import sqlite3

from legalrag.documents import get_chunks
from legalrag.retrieval.bm25 import bm25_search
from legalrag.retrieval.dense import dense_search
from legalrag.retrieval.embedder import Embedder
from legalrag.retrieval.expand import sibling_groups
from legalrag.retrieval.fusion import rrf
from legalrag.retrieval.rerank import Reranker, rerank
from legalrag.schemas import (
    Chunk,
    RetrievalConfig,
    RetrievalResult,
    RetrievalTrace,
    RetrievedChunk,
    StageHit,
)


def _validate(doc_ids: list[str], config: RetrievalConfig, reranker: Reranker | None) -> None:
    if not doc_ids:
        raise ValueError("doc_ids must not be empty")
    if not (config.use_bm25 or config.use_dense):
        raise ValueError("enable at least one of use_bm25 / use_dense")
    if config.fusion == "none" and config.use_bm25 and config.use_dense:
        raise ValueError("fusion='none' needs exactly one retriever enabled")
    if config.rerank and reranker is None:
        raise ValueError("rerank=True needs a reranker")


def _context(siblings: list[Chunk]) -> str:
    parts: list[str] = []
    prefix = siblings[0].text.split("\n\n", 1)[0] + "\n\n"
    for i, sib in enumerate(siblings):
        text = sib.text
        if i and text.startswith(prefix):
            text = text[len(prefix):]
        parts.append(text)
    return "\n\n".join(parts)


def retrieve(
    conn: sqlite3.Connection,
    query: str,
    doc_ids: list[str],
    config: RetrievalConfig,
    embedder: Embedder,
    reranker: Reranker | None,
) -> RetrievalResult:
    _validate(doc_ids, config, reranker)
    trace = RetrievalTrace()
    if not query.strip():
        return RetrievalResult(chunks=[], trace=trace)

    lists: list[list[StageHit]] = []
    if config.use_bm25:
        trace.bm25 = bm25_search(conn, query, doc_ids, config.candidate_k)
        lists.append(trace.bm25)
    if config.use_dense:
        trace.dense = dense_search(conn, embedder.embed_query(query), doc_ids, config.candidate_k)
        lists.append(trace.dense)
    trace.fused = rrf(lists, config.rrf_k) if config.fusion == "rrf" else lists[0]
    if not trace.fused:
        return RetrievalResult(chunks=[], trace=trace)

    if config.rerank:
        pool = trace.fused[: config.rerank_k]
        chunks = get_chunks(conn, [h.chunk_id for h in pool])
        ranked = rerank(query, [chunks[h.chunk_id] for h in pool], reranker, config.final_k)
        trace.reranked = [
            StageHit(chunk_id=c.id, rank=i, score=s) for i, (c, s) in enumerate(ranked, 1)
        ]
        final = ranked
    else:
        top = trace.fused[: config.final_k]
        chunks = get_chunks(conn, [h.chunk_id for h in top])
        final = [(chunks[h.chunk_id], h.score) for h in top]

    groups = sibling_groups(conn, [c for c, _ in final]) if config.expand_siblings else {}
    results = []
    for chunk, score in final:
        sibs = groups.get(chunk.id)
        results.append(
            RetrievedChunk(
                chunk=chunk,
                score=score,
                context=_context(sibs) if sibs else chunk.text,
                sibling_ids=[s.id for s in sibs if s.id != chunk.id] if sibs else [],
            )
        )
    return RetrievalResult(chunks=results, trace=trace)
