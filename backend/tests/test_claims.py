from legalrag.schemas import Claim
from legalrag.verify.claims import split_claims, summarize

ANSWER = (
    "Key points:\n"
    "- Either party may end the agreement for any reason [1].\n"
    "- It needs 60 days' written notice [1][2]. Prepaid fees are refunded [3].\n"
    "There is no early-termination fee.\n"
    "See Sec. 11.2 for details [7]."
)


def test_split_claims_markers_spans_and_rules():
    claims = split_claims(ANSWER, n_sources=3)
    assert [c.sources for c in claims] == [[1], [1, 2], [3], [], [7]]
    assert [c.verdict for c in claims] == [
        "unverified", "unverified", "unverified", "uncited", "invalid_citation",
    ]
    assert all(ANSWER[c.start : c.end].endswith(c.text) for c in claims)
    assert claims[0].text.startswith("Either party")


def test_comma_list_markers_and_exemptions():
    claims = split_claims("Yes.\n# Summary\nThe cap is 12 months of fees [1, 2].", n_sources=2)
    assert len(claims) == 1 and claims[0].sources == [1, 2]


def test_not_found_answer_has_no_claims():
    assert split_claims("Not found in this document.", n_sources=0) == []


def test_summarize_counts_supported():
    cs = [
        Claim(text="a b c d", start=0, end=7, sources=[1], verdict=v)
        for v in ("supported", "unsupported", "uncited")
    ]
    assert summarize(cs).model_dump(include={"supported", "total"}) == {"supported": 1, "total": 3}
