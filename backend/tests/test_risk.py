import json
import math
import re

import pytest

from legalrag.analysis.risk import run_risk
from legalrag.generation.llm import LLMError
from legalrag.ingest.jobs import create_document, ingest_document
from tests.fakes import FakeLLM


def responder_for(verdicts):
    def respond(messages, model):
        user = messages[-1]["content"]
        results = []
        for cid, text in re.findall(r'<clause id="(\d+)"[^>]*>\n(.*?)\n</clause>', user, re.S):
            v = verdicts(text)
            if v:
                results.append({"id": int(cid), **v})
        return json.dumps({"results": results})

    return respond


def test_findings_confirmed_quoted_and_sorted(db, ingested):
    def verdicts(text):
        if "terminate this Agreement" in text:
            return {
                "is_risk": True,
                "clause_type": "Termination Without Cause",
                "severity": "MEDIUM",
                "explanation": "Either side can walk away with 60 days' notice.",
                "quote": "Either party may terminate this Agreement for any reason",
            }
        if "Liability" in text:
            return {
                "is_risk": True,
                "clause_type": "Liability Cap or Waiver",
                "severity": "HIGH",
                "explanation": "Damages are limited.",
                "quote": "made up words that are not there",
            }
        return {
            "is_risk": False,
            "clause_type": "",
            "severity": "LOW",
            "explanation": "",
            "quote": "",
        }

    llm = FakeLLM(responder_for(verdicts))
    with db.session() as c:
        rep = run_risk(c, ingested.id, llm, "small")
    assert rep.findings and rep.findings[0].severity == "HIGH" and rep.findings[0].quote is None
    term = next(f for f in rep.findings if f.clause_type == "Termination Without Cause")
    assert term.quote.startswith("Either party may terminate") and term.clause_ref == "11.2"
    assert [f.id for f in rep.findings] == list(range(1, len(rep.findings) + 1))
    assert rep.counts["HIGH"] >= 1 and rep.chunks_scanned > rep.candidates > 0
    assert all(call[2] is True and call[0] == "small" for call in llm.calls)


def test_no_candidates_no_llm_call(db, settings, embedder, plain_letter_pdf):
    doc, _ = create_document(db, settings, "l.pdf", plain_letter_pdf.read_bytes())
    ingest_document(db, settings, embedder, doc.id)
    llm = FakeLLM(lambda m, model: "{}")
    with db.session() as c:
        rep = run_risk(c, doc.id, llm, "small")
    assert rep.findings == [] and llm.calls == [] and rep.candidates == 0


def test_bad_json_raises(db, ingested):
    with db.session() as c, pytest.raises(LLMError, match="could not be read"):
        run_risk(c, ingested.id, FakeLLM(lambda m, model: "not json"), "small")


def test_batches_of_six(db, ingested):
    llm = FakeLLM(responder_for(lambda t: None))
    with db.session() as c:
        rep = run_risk(c, ingested.id, llm, "small")
    assert len(llm.calls) == math.ceil(rep.candidates / 6)


def test_invalid_severity_and_unsent_ids_dropped(db, ingested):
    def respond(messages, model):
        return json.dumps(
            {
                "results": [
                    {
                        "id": 999,
                        "is_risk": True,
                        "clause_type": "X",
                        "severity": "HIGH",
                        "explanation": "e",
                        "quote": "",
                    },
                    {
                        "id": 1,
                        "is_risk": True,
                        "clause_type": "X",
                        "severity": "CRITICAL",
                        "explanation": "e",
                        "quote": "",
                    },
                ]
            }
        )

    with db.session() as c:
        rep = run_risk(c, ingested.id, FakeLLM(respond), "small")
    assert rep.findings == []


def test_tolerates_stringified_id_bool_and_lowercase_severity(db, ingested):
    """Real models in JSON mode sometimes send "1"/"true"/"medium" instead of 1/true/"MEDIUM"."""

    def respond(messages, model):
        for cid, text in re.findall(
            r'<clause id="(\d+)"[^>]*>\n(.*?)\n</clause>', messages[-1]["content"], re.S
        ):
            if "terminate this Agreement" in text:
                return json.dumps(
                    {
                        "results": [
                            {
                                "id": str(cid),
                                "is_risk": "true",
                                "clause_type": "Termination",
                                "severity": "medium",
                                "explanation": "e",
                                "quote": "terminate this Agreement for any reason",
                            }
                        ]
                    }
                )
        return json.dumps({"results": []})

    with db.session() as c:
        rep = run_risk(c, ingested.id, FakeLLM(respond), "small")
    assert len(rep.findings) == 1 and rep.findings[0].severity == "MEDIUM"
