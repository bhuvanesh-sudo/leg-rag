"""Compare two documents on fixed aspects, with citations into each side, in one LLM call."""

from __future__ import annotations

import json
import sqlite3

from legalrag.analysis.jsonutil import as_int
from legalrag.analysis.prompts import load_analysis_prompt
from legalrag.generation.context import build_sources
from legalrag.generation.llm import LLM, LLMError
from legalrag.retrieval.embedder import Embedder
from legalrag.retrieval.pipeline import retrieve
from legalrag.retrieval.rerank import Reranker
from legalrag.schemas import (
    CompareAspect,
    CompareDifference,
    CompareReport,
    CompareSource,
    RetrievalConfig,
)

ASPECTS: dict[str, tuple[str, str]] = {
    "termination": (
        "Termination and renewal",
        "termination, notice period, renewal and term of the agreement",
    ),
    "liability": (
        "Liability and indemnities",
        "limitation of liability, damages and indemnification",
    ),
    "payment": ("Fees and payment", "fees, prices, invoices and payment terms"),
    "ip": (
        "Intellectual property",
        "ownership and licence of intellectual property and work product",
    ),
    "confidentiality": (
        "Confidentiality",
        "confidential information and non-disclosure obligations",
    ),
}
PER_SIDE_K = 3
PER_SIDE_BUDGET = 1500
MISSING = "No comparison was returned for this aspect."
UNREADABLE = "The model's comparison could not be read. Run it again."


def _side(conn, query: str, doc_id: str, embedder, reranker):
    config = RetrievalConfig(final_k=PER_SIDE_K, expand_siblings=False)
    result = retrieve(conn, query, [doc_id], config, embedder, reranker)
    sources, _, texts = build_sources(result, PER_SIDE_BUDGET)
    out = [
        CompareSource(
            n=s.n,
            chunk_id=s.chunk_id,
            section_path=s.section_path,
            clause_ref=s.clause_ref,
            page_start=s.page_start,
            bboxes=s.bboxes,
        )
        for s in sources
    ]
    return out, texts


def _block(side: str, texts: dict[int, str]) -> str:
    if not texts:
        return f"Document {side}: nothing relevant found."
    parts = [f'<source id="{side}{n}">\n{t}\n</source>' for n, t in texts.items()]
    return f"Document {side}:\n" + "\n".join(parts)


def _numbers(values, valid: set[int]) -> list[int]:
    seen: list[int] = []
    for v in values or []:
        n = as_int(v)
        if n is not None and n in valid and n not in seen:
            seen.append(n)
    return seen


def run_compare(
    conn: sqlite3.Connection,
    doc_a: str,
    doc_b: str,
    embedder: Embedder,
    reranker: Reranker,
    llm: LLM,
    model: str,
) -> CompareReport:
    gathered = {}
    sections = []
    for key, (label, query) in ASPECTS.items():
        src_a, texts_a = _side(conn, query, doc_a, embedder, reranker)
        src_b, texts_b = _side(conn, query, doc_b, embedder, reranker)
        gathered[key] = (label, src_a, src_b)
        sections.append(
            f"## Aspect: {key} ({label})\n\n{_block('A', texts_a)}\n\n{_block('B', texts_b)}"
        )
    messages = [
        {"role": "system", "content": load_analysis_prompt("compare")},
        {"role": "user", "content": "\n\n".join(sections)},
    ]
    raw = llm.complete(messages, model=model, max_tokens=3000, json_mode=True)
    try:
        replies = json.loads(raw)["aspects"]
        if not isinstance(replies, list):
            raise TypeError
    except (ValueError, KeyError, TypeError) as exc:
        raise LLMError("bad_response", UNREADABLE) from exc
    by_key = {r.get("aspect"): r for r in replies if isinstance(r, dict)}

    aspects = []
    for key, (label, src_a, src_b) in gathered.items():
        reply = by_key.get(key)
        valid_a, valid_b = {s.n for s in src_a}, {s.n for s in src_b}
        if reply is None:
            summary, differences = MISSING, []
        else:
            summary = str(reply.get("summary") or "").strip() or MISSING
            differences = [
                CompareDifference(
                    change=str(d.get("change") or "").strip(),
                    favours=(
                        str(d.get("favours") or "").strip().lower()
                        if str(d.get("favours") or "").strip().lower() in {"a", "b"}
                        else "neutral"
                    ),
                    a=_numbers(d.get("a"), valid_a),
                    b=_numbers(d.get("b"), valid_b),
                )
                for d in reply.get("differences") or []
                if isinstance(d, dict) and str(d.get("change") or "").strip()
            ]
        aspects.append(
            CompareAspect(
                aspect=key,
                label=label,
                summary=summary,
                differences=differences,
                sources_a=src_a,
                sources_b=src_b,
            )
        )
    return CompareReport(doc_a=doc_a, doc_b=doc_b, aspects=aspects)
