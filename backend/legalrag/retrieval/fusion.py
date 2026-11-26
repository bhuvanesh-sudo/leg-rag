"""Reciprocal Rank Fusion: merge ranked lists by rank position, not raw score."""

from __future__ import annotations

from legalrag.schemas import StageHit


def rrf(rankings: list[list[StageHit]], k: int = 60) -> list[StageHit]:
    scores: dict[int, float] = {}
    best_rank: dict[int, int] = {}
    for ranking in rankings:
        for hit in ranking:
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (k + hit.rank)
            best_rank[hit.chunk_id] = min(best_rank.get(hit.chunk_id, hit.rank), hit.rank)
    order = sorted(scores, key=lambda cid: (-scores[cid], best_rank[cid], cid))
    return [StageHit(chunk_id=cid, rank=i, score=scores[cid]) for i, cid in enumerate(order, 1)]
