import json

import pytest

from legalrag.analysis.compare import ASPECTS, run_compare
from legalrag.generation.llm import LLMError
from legalrag.ingest.jobs import create_document, ingest_document
from tests.fakes import FakeLLM


@pytest.fixture
def other(db, settings, embedder, plain_letter_pdf):
    doc, _ = create_document(db, settings, "l.pdf", plain_letter_pdf.read_bytes())
    ingest_document(db, settings, embedder, doc.id)
    return doc


def test_compare_structure_and_citation_cleanup(db, embedder, reranker, ingested, other):
    reply = {
        "aspects": [
            {
                "aspect": "termination",
                "summary": "A allows exit on notice; B is informal.",
                "differences": [
                    {
                        "change": "A needs 60 days' notice",
                        "favours": "neutral",
                        "a": [1, 9],
                        "b": [1],
                    }
                ],
            }
        ]
    }
    llm = FakeLLM(lambda m, model: json.dumps(reply))
    with db.session() as c:
        rep = run_compare(c, ingested.id, other.id, embedder, reranker, llm, "big")
    assert [a.aspect for a in rep.aspects] == list(ASPECTS)
    term = rep.aspects[0]
    assert term.label == "Termination and renewal" and term.differences[0].a == [1]
    assert 1 <= len(term.sources_a) <= 3 and 1 <= len(term.sources_b) <= 3
    assert rep.aspects[1].summary == "No comparison was returned for this aspect."
    assert len(llm.calls) == 1 and '<source id="A1">' in llm.calls[0][1][-1]["content"]


def test_compare_prompt_budget(db, embedder, reranker, ingested, other):
    llm = FakeLLM(lambda m, model: json.dumps({"aspects": []}))
    with db.session() as c:
        run_compare(c, ingested.id, other.id, embedder, reranker, llm, "big")
    user = llm.calls[0][1][-1]["content"]
    assert len(user) <= len(ASPECTS) * 2 * (1500 + 400) + 2000


def test_compare_bad_json(db, embedder, reranker, ingested, other):
    with db.session() as c, pytest.raises(LLMError, match="comparison could not be read"):
        run_compare(
            c, ingested.id, other.id, embedder, reranker, FakeLLM(lambda m, model: "x"), "big"
        )


def test_invalid_favours_becomes_neutral(db, embedder, reranker, ingested, other):
    reply = {
        "aspects": [
            {
                "aspect": "payment",
                "summary": "s",
                "differences": [{"change": "c", "favours": "customer", "a": [], "b": []}],
            }
        ]
    }
    with db.session() as c:
        rep = run_compare(
            c,
            ingested.id,
            other.id,
            embedder,
            reranker,
            FakeLLM(lambda m, model: json.dumps(reply)),
            "big",
        )
    pay = next(a for a in rep.aspects if a.aspect == "payment")
    assert pay.differences[0].favours == "neutral"


def test_tolerates_stringified_numbers_and_uppercase_favours(
    db, embedder, reranker, ingested, other
):
    reply = {
        "aspects": [
            {
                "aspect": "payment",
                "summary": "s",
                "differences": [{"change": "c", "favours": "A", "a": ["1"], "b": []}],
            }
        ]
    }
    with db.session() as c:
        rep = run_compare(
            c,
            ingested.id,
            other.id,
            embedder,
            reranker,
            FakeLLM(lambda m, model: json.dumps(reply)),
            "big",
        )
    pay = next(a for a in rep.aspects if a.aspect == "payment")
    assert pay.differences[0].favours == "a" and pay.differences[0].a == [1]
