from pathlib import Path

import pytest

from eval.abstain import ScoredQuestion, best_threshold, score_questions, sweep, thresholds
from eval.datasets.cuad import load_cuad
from eval.datasets.qa import QAItem

MINI = Path(__file__).parent / "fixtures" / "cuad_mini.json"
SAMPLES_DIR = Path(__file__).parents[1] / "samples"

Q = [
    ScoredQuestion("a", True, 2.0),
    ScoredQuestion("b", True, -1.0),
    ScoredQuestion("c", False, -3.0),
    ScoredQuestion("d", False, 0.5),
    ScoredQuestion("e", False, None),
]


def test_sweep_accuracy():
    rows = {r["threshold"]: r for r in sweep(Q, [-2.0, 0.0, 1.0])}
    assert rows[-2.0]["accuracy"] == pytest.approx(4 / 5)  # a,b answered; c,e abstain; d answers wrongly
    assert rows[0.0]["accuracy"] == pytest.approx(3 / 5)
    assert rows[1.0]["accuracy"] == pytest.approx(4 / 5)
    assert rows[1.0]["abstained_unanswerable"] == 3 and rows[1.0]["answered_answerable"] == 1


def test_best_threshold_ties_toward_current():
    rows = [{"threshold": t, "balanced_accuracy": a} for t, a in [(-3.0, 0.8), (-2.0, 0.8), (1.0, 0.6)]]
    assert best_threshold(rows, current=-2.0) == -2.0
    assert best_threshold(rows, current=-4.0) == -3.0


def test_thresholds_range():
    ts = thresholds()
    assert ts[0] == -8.0 and ts[-1] == 4.0 and len(ts) == 25


def test_score_questions_on_fixture(tmp_path, embedder, reranker):
    qa = [QAItem("s-1", "supply_agreement.pdf", "When does the agreement end?", "x", ["y"], True)]
    out = score_questions(qa, load_cuad(MINI), embedder, reranker, tmp_path, SAMPLES_DIR)
    assert len(out["qa"]) == 1 and len(out["cuad"]) == 82
    assert all(q.top_score is not None for q in out["qa"])
    assert sum(q.answerable for q in out["cuad"]) == sum(
        cq.answerable for c in load_cuad(MINI) for cq in c.questions
    )


def test_cli_sweep(tmp_path, monkeypatch, embedder, reranker):
    from eval.run import main
    from legalrag.config import get_settings
    from legalrag.db import Database
    from legalrag.eval_runs import list_eval_runs

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    try:
        assert main(["sweep", "--dataset", str(MINI)], embedder, reranker) == 0
    finally:
        get_settings.cache_clear()
    report = next((tmp_path / "eval" / "reports").glob("*-sweep.md")).read_text(encoding="utf-8")
    assert "| combined | 122 |" in report and "Set `ABSTAIN_THRESHOLD` to" in report
    with Database(tmp_path / "data" / "legalrag.db").session() as c:
        [run] = list_eval_runs(c)
    assert run.kind == "sweep" and set(run.metrics["best"]) == {"qa", "cuad", "combined"}


def test_balanced_accuracy_drives_best_threshold():
    rows = {r["threshold"]: r for r in sweep(Q, [-2.0, 1.0, 3.0])}
    assert rows[1.0]["balanced_accuracy"] == pytest.approx((1 / 2 + 3 / 3) / 2)
    assert rows[3.0]["accuracy"] == pytest.approx(3 / 5) and rows[3.0]["balanced_accuracy"] == pytest.approx(0.5)
    assert rows[-2.0]["balanced_accuracy"] == pytest.approx((2 / 2 + 2 / 3) / 2)
    assert best_threshold(list(rows.values()), current=1.0) == -2.0
