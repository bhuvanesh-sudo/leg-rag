import json

import pytest

from legalrag.analysis.worry import run_worry
from legalrag.generation.llm import LLMError
from legalrag.schemas import RiskFinding, RiskReport
from tests.fakes import FakeLLM


def finding(i, sev="HIGH"):
    return RiskFinding(
        id=i,
        clause_type="Non-Compete",
        severity=sev,
        explanation="x",
        quote="q",
        chunk_id=i,
        section_path="",
        clause_ref=None,
        page_start=1,
        page_end=1,
        bboxes=[],
    )


def report(findings):
    counts = {s: sum(f.severity == s for f in findings) for s in ("HIGH", "MEDIUM", "LOW")}
    return RiskReport(
        doc_id="d", findings=findings, counts=counts, chunks_scanned=9, candidates=len(findings)
    )


def test_worry_without_findings_skips_llm():
    llm = FakeLLM(lambda m, model: "{}")
    rep = run_worry(report([]), llm, "big")
    assert rep.items == [] and llm.calls == []
    assert rep.summary == "The risk scan found nothing that stands out in this document."


def test_items_validated_sorted_renumbered():
    reply = {
        "summary": "Two things matter.",
        "items": [
            {"priority": 5, "title": "B", "why": "w", "ask": "a", "finding_ids": [2, 99]},
            {"priority": 1, "title": "A", "why": "w", "ask": "a", "finding_ids": [1]},
            {"priority": 2, "title": "Ghost", "why": "w", "ask": "a", "finding_ids": [42]},
        ],
    }
    llm = FakeLLM(lambda m, model: json.dumps(reply))
    rep = run_worry(report([finding(1), finding(2, "LOW")]), llm, "big")
    assert [(i.priority, i.title, i.finding_ids) for i in rep.items] == [
        (1, "A", [1]),
        (2, "B", [2]),
    ]
    assert (
        rep.summary == "Two things matter." and llm.calls[0][0] == "big" and llm.calls[0][2] is True
    )


def test_worry_bad_json():
    with pytest.raises(LLMError, match="worry list could not be read"):
        run_worry(report([finding(1)]), FakeLLM(lambda m, model: "nope"), "big")


def test_tolerates_stringified_finding_ids_and_priority():
    reply = {
        "summary": "s",
        "items": [{"priority": "1", "title": "t", "why": "w", "ask": "a", "finding_ids": ["1"]}],
    }
    llm = FakeLLM(lambda m, model: json.dumps(reply))
    rep = run_worry(report([finding(1)]), llm, "big")
    assert rep.items and rep.items[0].finding_ids == [1]
