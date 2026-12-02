"""Pure metric functions for the end-to-end evaluation."""

from __future__ import annotations

import re

from eval.metrics import recall_at_k
from legalrag.verify.claims import NOT_FOUND

_MARKER = re.compile(r"\[\d+(?:\s*,\s*\d+)*\]")
_NUMBER = re.compile(r"\d+")
_MODAL = re.compile(r"\b(may|shall|will|must|can)\b")


def _norm(text: str) -> str:
    return " ".join(text.split())


def abstained(answer: str) -> bool:
    return answer.strip() == NOT_FOUND


def cited_numbers(claims: list[dict]) -> list[int]:
    seen: list[int] = []
    for claim in claims:
        for n in claim.get("sources", []):
            if n not in seen:
                seen.append(n)
    return seen


def citation_scores(
    cited: list[int], gold_flags: dict[int, bool], gold_found: int, gold_total: int
) -> tuple[float | None, float]:
    precision = sum(gold_flags.get(n, False) for n in cited) / len(cited) if cited else None
    recall = gold_found / gold_total if gold_total else 0.0
    return precision, recall


def _contains(text: str, quote: str) -> bool:
    """Exact match after collapsing whitespace. Gold quotes are copied from the same extraction,
    so fuzzy matching would only add false credit (e.g. 'two years' vs 'three years')."""
    q = _norm(quote)
    return bool(q) and q in _norm(text)


def gold_flags_for_qa(
    sources_text: dict[int, str], gold_quotes: list[str]
) -> tuple[dict[int, bool], int]:
    flags = {n: any(_contains(t, q) for q in gold_quotes) for n, t in sources_text.items()}
    found = sum(any(_contains(t, q) for t in sources_text.values()) for q in gold_quotes)
    return flags, found


def _overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def gold_flags_for_cuad(
    source_spans: dict[int, list[tuple[int, int]]], answers: list[tuple[int, int]]
) -> tuple[dict[int, bool], float]:
    flags = {
        n: any(_overlaps(s, a) for s in spans for a in answers) for n, spans in source_spans.items()
    }
    covered = recall_at_k([[s for spans in source_spans.values() for s in spans]], answers, 1)
    return flags, covered


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def aggregate_e2e(records: list[dict]) -> dict:
    """Faithfulness leaves out claims the verifier could not check (provider errors)."""
    unchecked = sum(r.get("unverified_claims", 0) for r in records)
    total_claims = sum(r["total_claims"] for r in records) - unchecked
    answered = [r for r in records if r["answerable"] and not r["abstained"]]
    correct_abstain = sum(r["answerable"] != r["abstained"] for r in records)
    return {
        "n": len(records),
        "faithfulness": sum(r["supported"] for r in records) / total_claims if total_claims else None,
        "citation_precision": _mean([r["precision"] for r in records if r["precision"] is not None]),
        "citation_recall": _mean([r["recall"] for r in answered if r["recall"] is not None]),
        "abstention_accuracy": correct_abstain / len(records) if records else None,
        "answer_correctness": _mean(
            [r["correctness"] for r in records if r["correctness"] is not None]
        ),
        "unchecked_claims": unchecked,
        "judge_errors": sum(bool(r.get("judge_error")) for r in records),
    }


def plant_error(claim_text: str) -> str | None:
    """Make a claim false: bump its first number by 7, else negate its first modal verb."""
    markers = [m.span() for m in _MARKER.finditer(claim_text)]
    for m in _NUMBER.finditer(claim_text):
        if any(a <= m.start() < b for a, b in markers):
            continue
        return claim_text[: m.start()] + str(int(m.group()) + 7) + claim_text[m.end() :]
    m = _MODAL.search(claim_text)
    if m:
        return claim_text[: m.end()] + " not" + claim_text[m.end() :]
    return None
