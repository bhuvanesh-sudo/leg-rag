"""Retrieval metrics measured by how much of the lawyer-marked answer text the results cover.

Each ranked result is the list of document character spans it covers: its chunk's span, the
heading text repeated at the top of a split piece, and (for configs that expand siblings) the
spans of its sibling pieces. Counting covered answer characters, rather than gold chunks, means
duplicate copies of the same text (chunk overlap, repeated headings) are never counted twice.
"""

from __future__ import annotations

import math

Span = tuple[int, int]
Ranked = list[list[Span]]
KEYS = ("recall@1", "recall@3", "recall@5", "recall@10", "mrr", "ndcg@5")


def _merge(spans: list[Span]) -> list[Span]:
    merged: list[list[int]] = []
    for start, end in sorted(s for s in spans if s[1] > s[0]):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(a, b) for a, b in merged]


def _length(spans: list[Span]) -> int:
    return sum(b - a for a, b in spans)


def _intersection(a: list[Span], b: list[Span]) -> int:
    """Length of the intersection of two merged span lists."""
    i = j = total = 0
    while i < len(a) and j < len(b):
        lo, hi = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if hi > lo:
            total += hi - lo
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return total


def _covered(ranked: Ranked, answers: list[Span], k: int) -> float:
    gold = _merge(answers)
    total = _length(gold)
    if total == 0:
        return 0.0
    hit = _merge([s for result in ranked[:k] for s in result])
    return _intersection(gold, hit) / total


def recall_at_k(ranked: Ranked, answers: list[Span], k: int) -> float:
    return _covered(ranked, answers, k)


def mrr(ranked: Ranked, answers: list[Span]) -> float:
    gold = _merge(answers)
    for i, result in enumerate(ranked, start=1):
        if _intersection(gold, _merge(result)) > 0:
            return 1.0 / i
    return 0.0


def ndcg_at_k(ranked: Ranked, answers: list[Span], k: int = 5) -> float:
    """Gain at rank i = share of answer text newly covered there. The ideal (1.0) covers all of it
    at rank 1, so the score is the rank-discounted share of the answer found in the top k."""
    score, previous = 0.0, 0.0
    for i in range(1, min(k, len(ranked)) + 1):
        now = _covered(ranked, answers, i)
        score += (now - previous) / math.log2(i + 1)
        previous = now
    return score


def score_query(ranked: Ranked, answers: list[Span]) -> dict[str, float]:
    return {
        "recall@1": recall_at_k(ranked, answers, 1),
        "recall@3": recall_at_k(ranked, answers, 3),
        "recall@5": recall_at_k(ranked, answers, 5),
        "recall@10": recall_at_k(ranked, answers, 10),
        "mrr": mrr(ranked, answers),
        "ndcg@5": ndcg_at_k(ranked, answers, 5),
    }


def aggregate(scores: list[dict[str, float]]) -> dict[str, float] | None:
    if not scores:
        return None
    return {key: sum(s[key] for s in scores) / len(scores) for key in scores[0]}
