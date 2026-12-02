"""Worry list: the risk findings turned into prioritised concerns to raise before signing."""

from __future__ import annotations

import json

from legalrag.analysis.jsonutil import as_int
from legalrag.analysis.prompts import load_analysis_prompt
from legalrag.generation.llm import LLM, LLMError
from legalrag.schemas import RiskReport, WorryItem, WorryReport

NOTHING_FOUND = "The risk scan found nothing that stands out in this document."
UNREADABLE = "The model's worry list could not be read. Run it again."


def run_worry(risk: RiskReport, llm: LLM, model: str) -> WorryReport:
    if not risk.findings:
        return WorryReport(doc_id=risk.doc_id, summary=NOTHING_FOUND, items=[])
    findings = [
        {
            "id": f.id,
            "type": f.clause_type,
            "severity": f.severity,
            "explanation": f.explanation,
            "quote": f.quote or "",
            "where": f.section_path or f"page {f.page_start}",
        }
        for f in risk.findings
    ]
    messages = [
        {"role": "system", "content": load_analysis_prompt("worry")},
        {"role": "user", "content": json.dumps({"findings": findings}, ensure_ascii=False)},
    ]
    raw = llm.complete(messages, model=model, max_tokens=2500, json_mode=True)
    try:
        data = json.loads(raw)
        summary = str(data.get("summary") or "").strip()
        raw_items = data["items"]
        if not isinstance(raw_items, list):
            raise TypeError
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise LLMError("bad_response", UNREADABLE) from exc

    known = {f.id for f in risk.findings}
    items: list[tuple[int, WorryItem]] = []
    for i, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        ids = [as_int(x) for x in item.get("finding_ids") or []]
        ids = [x for x in ids if x is not None and x in known]
        if not ids:
            continue
        rank = as_int(item.get("priority"))
        rank = rank if rank is not None else 10**6 + i
        items.append(
            (
                rank,
                WorryItem(
                    priority=0,
                    title=str(item.get("title") or "").strip(),
                    why=str(item.get("why") or "").strip(),
                    ask=str(item.get("ask") or "").strip(),
                    finding_ids=ids,
                ),
            )
        )
    items.sort(key=lambda x: x[0])
    ordered = [w.model_copy(update={"priority": n}) for n, (_, w) in enumerate(items, start=1)]
    return WorryReport(doc_id=risk.doc_id, summary=summary, items=ordered)
