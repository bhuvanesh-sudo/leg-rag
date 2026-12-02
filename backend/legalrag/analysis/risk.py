"""Risk scan: keyword candidates from every chunk, confirmed and explained by the utility model."""

from __future__ import annotations

import json
import sqlite3

from legalrag.analysis.jsonutil import as_bool, as_int
from legalrag.analysis.patterns import Candidate, find_candidates
from legalrag.analysis.prompts import load_analysis_prompt
from legalrag.documents import list_chunks
from legalrag.generation.llm import LLM, LLMError
from legalrag.schemas import RiskFinding, RiskReport
from legalrag.verify.checker import match_quote

BATCH_SIZE = 6
SEVERITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
UNREADABLE = "The model's risk review could not be read. Run it again."


def _ask(batch: list[tuple[int, Candidate]], llm: LLM, model: str) -> dict[int, dict]:
    blocks = [
        f'<clause id="{cid}" hints="{", ".join(c.types)}">\n{c.chunk.text}\n</clause>'
        for cid, c in batch
    ]
    messages = [
        {"role": "system", "content": load_analysis_prompt("risk")},
        {"role": "user", "content": "\n\n".join(blocks)},
    ]
    raw = llm.complete(messages, model=model, max_tokens=2000, json_mode=True)
    try:
        results = json.loads(raw)["results"]
        if not isinstance(results, list):
            raise TypeError
    except (ValueError, KeyError, TypeError) as exc:
        raise LLMError("bad_response", UNREADABLE) from exc
    allowed = {cid for cid, _ in batch}
    out: dict[int, dict] = {}
    for item in results:
        if not isinstance(item, dict):
            continue
        cid = as_int(item.get("id"))
        if cid is not None and cid in allowed:
            out[cid] = item
    return out


def run_risk(conn: sqlite3.Connection, doc_id: str, llm: LLM, model: str) -> RiskReport:
    chunks = list_chunks(conn, doc_id)
    candidates = find_candidates(chunks)
    numbered = list(enumerate(candidates, start=1))
    confirmed: list[tuple[Candidate, dict]] = []
    for start in range(0, len(numbered), BATCH_SIZE):
        batch = numbered[start : start + BATCH_SIZE]
        verdicts = _ask(batch, llm, model)
        for cid, cand in batch:
            v = verdicts.get(cid)
            if not v or as_bool(v.get("is_risk")) is not True:
                continue
            severity = str(v.get("severity") or "").strip().upper()
            if severity in SEVERITY_ORDER:
                confirmed.append((cand, {**v, "severity": severity}))

    confirmed.sort(key=lambda cv: (SEVERITY_ORDER[cv[1]["severity"]], cv[0].chunk.ord))
    findings = []
    for i, (cand, v) in enumerate(confirmed, start=1):
        c = cand.chunk
        findings.append(
            RiskFinding(
                id=i,
                clause_type=str(v.get("clause_type") or "").strip() or cand.types[0],
                severity=v["severity"],
                explanation=str(v.get("explanation") or "").strip(),
                quote=match_quote(str(v.get("quote") or ""), [c.text]),
                chunk_id=c.id,
                section_path=c.section_path,
                clause_ref=c.clause_ref,
                page_start=c.page_start,
                page_end=c.page_end,
                bboxes=c.bboxes,
            )
        )
    counts = {s: sum(f.severity == s for f in findings) for s in SEVERITY_ORDER}
    return RiskReport(
        doc_id=doc_id,
        findings=findings,
        counts=counts,
        chunks_scanned=len(chunks),
        candidates=len(candidates),
    )
