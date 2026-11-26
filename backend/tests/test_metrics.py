import math

import pytest

from eval.metrics import aggregate, mrr, ndcg_at_k, recall_at_k, score_query

KEYS = {"recall@1", "recall@3", "recall@5", "recall@10", "mrr", "ndcg@5"}


def test_duplicate_copies_do_not_cap_recall():
    # The answer sits in the overlap of two pieces; retrieving either one covers it fully.
    answers = [(100, 150)]
    piece_a, piece_b = [(0, 200)], [(120, 400)]
    assert recall_at_k([piece_a], answers, 1) == 1.0
    assert recall_at_k([piece_b], answers, 1) == pytest.approx(30 / 50)
    assert ndcg_at_k([piece_a], answers, 5) == 1.0


def test_repeated_heading_prefix_counts_for_each_piece():
    answers = [(10, 40)]
    piece = [(500, 1600), (0, 60)]  # body span + repeated heading span
    assert recall_at_k([piece], answers, 1) == 1.0 and mrr([piece], answers) == 1.0


def test_partial_coverage_recall_mrr_ndcg():
    answers = [(0, 100)]
    ranked = [[(300, 400)], [(0, 50)], [(50, 100)]]
    assert recall_at_k(ranked, answers, 1) == 0.0
    assert recall_at_k(ranked, answers, 2) == 0.5 and recall_at_k(ranked, answers, 3) == 1.0
    assert mrr(ranked, answers) == 0.5
    assert ndcg_at_k(ranked, answers, 5) == pytest.approx(0.5 / math.log2(3) + 0.5 / math.log2(4))


def test_overlapping_results_are_not_double_counted():
    answers = [(0, 100), (90, 120)]  # merged answer text is 120 chars
    ranked = [[(0, 60)], [(0, 60)], [(60, 120)]]
    assert recall_at_k(ranked, answers, 2) == pytest.approx(0.5)
    assert ndcg_at_k(ranked, answers, 5) == pytest.approx(0.5 + 0.5 / math.log2(4))


def test_no_coverage_and_empty_answers_score_zero():
    assert set(score_query([[(500, 600)]], [(0, 10)]).values()) == {0.0}
    assert set(score_query([[(0, 10)]], []).values()) == {0.0}


def test_score_query_keys_and_aggregate():
    assert set(score_query([[(0, 10)]], [(0, 10)])) == KEYS
    assert aggregate([{"mrr": 1.0}, {"mrr": 0.0}]) == {"mrr": 0.5}


def test_aggregate_empty_is_none():
    assert aggregate([]) is None
