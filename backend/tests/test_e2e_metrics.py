import pytest

from eval.e2e_metrics import (
    abstained,
    aggregate_e2e,
    citation_scores,
    cited_numbers,
    gold_flags_for_cuad,
    gold_flags_for_qa,
    plant_error,
)


def test_abstained_and_cited_numbers():
    assert abstained(" Not found in this document. ") and not abstained("Yes [1].")
    assert cited_numbers([{"sources": [2, 1]}, {"sources": [1, 3]}, {"sources": []}]) == [2, 1, 3]


def test_citation_metrics_without_citations():
    assert citation_scores([], {}, 0, 2) == (None, 0.0)


def test_citation_precision_and_recall():
    precision, recall = citation_scores([1, 2, 3], {1: True, 2: False, 3: True}, 1, 2)
    assert precision == pytest.approx(2 / 3) and recall == 0.5


def test_gold_flags_for_qa():
    texts = {
        1: "11.2 Either party may terminate this Agreement upon sixty (60) days notice.",
        2: "Fees are due monthly.",
    }
    flags, found = gold_flags_for_qa(
        texts,
        ["Either party may terminate this Agreement upon sixty (60) days notice", "not present anywhere here"],
    )
    assert flags == {1: True, 2: False} and found == 1


def test_gold_flags_for_cuad():
    flags, covered = gold_flags_for_cuad({1: [(0, 100)], 2: [(200, 300)]}, [(50, 150)])
    assert flags == {1: True, 2: False} and covered == pytest.approx(0.5)


def test_abstention_accuracy_counts_both_errors():
    recs = [
        dict(answerable=True, abstained=False, supported=2, total_claims=2, precision=1.0, recall=1.0, correctness=1.0),
        dict(answerable=True, abstained=True, supported=0, total_claims=0, precision=None, recall=None, correctness=0.0),
        dict(answerable=False, abstained=False, supported=0, total_claims=1, precision=None, recall=None, correctness=None),
        dict(answerable=False, abstained=True, supported=0, total_claims=0, precision=None, recall=None, correctness=None),
    ]
    agg = aggregate_e2e(recs)
    assert agg["abstention_accuracy"] == 0.5 and agg["n"] == 4
    assert agg["faithfulness"] == pytest.approx(2 / 3) and agg["citation_precision"] == 1.0
    assert agg["citation_recall"] == 1.0 and agg["answer_correctness"] == 0.5


def test_aggregate_empty():
    assert aggregate_e2e([])["n"] == 0 and aggregate_e2e([])["faithfulness"] is None


def test_plant_error():
    assert plant_error("Notice is 60 days [1].") == "Notice is 67 days [1]."
    assert plant_error("Either party may terminate [1].") == "Either party may not terminate [1]."
    assert plant_error("Confidential information stays secret [2].") is None


def test_unchecked_claims_left_out_of_faithfulness():
    recs = [dict(answerable=True, abstained=False, supported=1, total_claims=3, unverified_claims=2,
                 precision=None, recall=None, correctness=None, judge_error=True)]
    agg = aggregate_e2e(recs)
    assert agg["faithfulness"] == 1.0 and agg["unchecked_claims"] == 2 and agg["judge_errors"] == 1


def test_near_miss_quote_is_not_gold():
    texts = {1: "Each Seller agrees that for a period commencing on the Effective Date and ending three years after the Closing Date"}
    flags, found = gold_flags_for_qa(
        texts, ["Each Seller agrees that for a period commencing on the Effective Date and ending two years after the Closing Date"]
    )
    assert flags == {1: False} and found == 0
