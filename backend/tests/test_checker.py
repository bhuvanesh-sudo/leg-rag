import json

import pytest

from legalrag.generation.llm import LLMError
from legalrag.schemas import Claim
from legalrag.verify.checker import verify_claims
from tests.fakes import FakeLLM

SRC = {
    1: "11.2 Termination for Convenience. Either party may terminate this Agreement for any "
    "reason upon sixty (60) days' prior written notice.",
    2: "11.3 Refunds. Upon termination under 11.2, Provider shall refund any prepaid Fees.",
}


def claims():
    return [
        Claim(text="Either party can end it for any reason.", start=0, end=1, sources=[1], verdict="unverified"),
        Claim(text="Notice is 30 days.", start=0, end=1, sources=[1], verdict="unverified"),
        Claim(text="Prepaid fees are refunded.", start=0, end=1, sources=[2], verdict="unverified"),
        Claim(text="No fee applies.", start=0, end=1, sources=[], verdict="uncited"),
    ]


def responder(results):
    return lambda messages, model: json.dumps({"results": results})


def test_verdicts_and_quote_check():
    llm = FakeLLM(responder([
        {"id": 0, "verdict": "supported", "quote": "Either party may terminate this Agreement for any reason"},
        {"id": 1, "verdict": "supported", "quote": "thirty (30) days notice"},
        {"id": 2, "verdict": "partially_supported", "quote": "Provider shall refund any prepaid Fees"},
    ]))
    out = verify_claims(claims(), SRC, llm, "small")
    assert [c.verdict for c in out] == ["supported", "unsupported", "partially_supported", "uncited"]
    assert out[0].quote.startswith("Either party")
    assert llm.calls[0][0] == "small" and llm.calls[0][2] is True and len(llm.calls) == 1


def test_malformed_json_marks_unverified():
    out = verify_claims(claims(), SRC, FakeLLM(lambda m, model: '{"results": [{"id": 0, "verd'), "small")
    assert [c.verdict for c in out] == ["unverified", "unverified", "unverified", "uncited"]


def test_llm_error_marks_unverified():
    llm = FakeLLM(lambda m, model: "", fail_with=LLMError("timeout", "slow"))
    assert [c.verdict for c in verify_claims(claims(), SRC, llm, "small")][:3] == ["unverified"] * 3


def test_unknown_verdict_and_missing_ids_stay_unverified():
    llm = FakeLLM(responder([{"id": 0, "verdict": "maybe", "quote": ""}, {"id": "x"}]))
    assert [c.verdict for c in verify_claims(claims(), SRC, llm, "small")][:3] == ["unverified"] * 3


def test_batches_of_eight():
    many = [
        Claim(text=f"Claim {i} holds here.", start=0, end=1, sources=[1], verdict="unverified")
        for i in range(17)
    ]
    llm = FakeLLM(responder([]))
    verify_claims(many, SRC, llm, "small")
    assert len(llm.calls) == 3


def test_model_cannot_change_rule_verdicts_or_unsent_ids():
    cs = [
        Claim(text="Fees are refunded in full.", start=0, end=1, sources=[2, 7], verdict="invalid_citation"),
        Claim(text="Either party can end it for any reason.", start=0, end=1, sources=[1], verdict="unverified"),
        Claim(text="No fee applies here at all.", start=0, end=1, sources=[], verdict="uncited"),
    ]
    llm = FakeLLM(responder([
        {"id": 0, "verdict": "supported", "quote": "Provider shall refund any prepaid Fees"},
        {"id": True, "verdict": "unsupported", "quote": ""},
        {"id": 2, "verdict": "unsupported", "quote": ""},
    ]))
    out = verify_claims(cs, SRC, llm, "small")
    assert [c.verdict for c in out] == ["invalid_citation", "unverified", "uncited"]


def test_each_source_listed_once_per_batch():
    many = [
        Claim(text=f"Claim {i} holds here.", start=0, end=1, sources=[1], verdict="unverified")
        for i in range(8)
    ]
    llm = FakeLLM(responder([]))
    verify_claims(many, SRC, llm, "small")
    user = llm.calls[0][1][1]["content"]
    assert user.count(SRC[1][:40]) == 1


@pytest.mark.parametrize(
    "quote",
    [
        "the",
        "Neither party may terminate this Agreement for any reason",
        "ninety (90) days' prior written notice",
        SRC[1] + " and the Provider may also charge a termination fee of 5,000 dollars.",
    ],
)
def test_weak_or_altered_quotes_are_rejected(quote):
    c = [Claim(text="Either party can end it for any reason.", start=0, end=1, sources=[1], verdict="unverified")]
    out = verify_claims(c, SRC, FakeLLM(responder([{"id": 0, "verdict": "supported", "quote": quote}])), "s")
    assert out[0].verdict == "unsupported"


def test_stored_quote_is_the_contract_text():
    c = [Claim(text="Either party can end it for any reason.", start=0, end=1, sources=[1], verdict="unverified")]
    quote = "Either party may terminate this agreement for any reason"  # lower-case 'agreement'
    out = verify_claims(c, SRC, FakeLLM(responder([{"id": 0, "verdict": "supported", "quote": quote}])), "s")
    assert out[0].verdict == "supported"
    assert out[0].quote in SRC[1] and "Agreement" in out[0].quote


def test_rate_limit_is_reported_to_caller():
    errors = []
    llm = FakeLLM(lambda m, model: "", fail_with=LLMError("rate_limited", "limit"))
    out = verify_claims(claims(), SRC, llm, "small", errors=errors)
    assert errors == ["rate_limited"] and out[0].verdict == "unverified"
