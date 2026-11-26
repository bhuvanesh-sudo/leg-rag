"""Cross-encoder reranking behind a small protocol so tests can use a fake."""

from __future__ import annotations

from typing import Protocol

from legalrag.schemas import Chunk


class Reranker(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(self, model_name: str):
        from sentence_transformers import CrossEncoder  # heavy import, load lazily

        self.model = CrossEncoder(model_name)

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        return [float(s) for s in self.model.predict([(query, t) for t in texts])]


def rerank(query: str, chunks: list[Chunk], reranker: Reranker, k: int) -> list[tuple[Chunk, float]]:
    scores = reranker.score(query, [c.text for c in chunks])
    ranked = sorted(zip(chunks, scores, strict=True), key=lambda pair: -pair[1])  # stable
    return ranked[:k]
