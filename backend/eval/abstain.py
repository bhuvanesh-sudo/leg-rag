"""Choose the abstain threshold from retrieval scores alone (no LLM calls).

A question abstains when its top rerank score is below the threshold. Accuracy counts answerable
questions that were answered plus unanswerable questions that abstained.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from eval.datasets.cuad import CuadContract
from eval.datasets.qa import QAItem
from eval.index import build_eval_index, index_samples
from eval.progress import Progress
from legalrag.db import Database, migrate
from legalrag.retrieval.embedder import Embedder
from legalrag.retrieval.pipeline import retrieve
from legalrag.retrieval.rerank import Reranker
from legalrag.schemas import RetrievalConfig, RetrievalResult


@dataclass
class ScoredQuestion:
    id: str
    answerable: bool
    top_score: float | None


def thresholds(lo: float = -8.0, hi: float = 4.0, step: float = 0.5) -> list[float]:
    n = int(round((hi - lo) / step))
    return [round(lo + i * step, 4) for i in range(n + 1)]


def sweep(questions: list[ScoredQuestion], ts: list[float]) -> list[dict]:
    """Accuracy, plus balanced accuracy (mean of the answered-rate on answerable questions and the
    declined-rate on unanswerable ones), which is not skewed by mostly-unanswerable sets."""
    n_yes = sum(q.answerable for q in questions)
    n_no = len(questions) - n_yes
    rows = []
    for t in ts:
        answered_ok = abstained_ok = 0
        for q in questions:
            abstains = q.top_score is None or q.top_score < t
            if q.answerable and not abstains:
                answered_ok += 1
            elif not q.answerable and abstains:
                abstained_ok += 1
        rows.append(
            {
                "threshold": t,
                "accuracy": (answered_ok + abstained_ok) / len(questions) if questions else 0.0,
                "balanced_accuracy": _balanced(answered_ok, n_yes, abstained_ok, n_no),
                "answered_answerable": answered_ok,
                "abstained_unanswerable": abstained_ok,
            }
        )
    return rows


def _balanced(answered_ok: int, n_yes: int, abstained_ok: int, n_no: int) -> float:
    rates = [x / n for x, n in ((answered_ok, n_yes), (abstained_ok, n_no)) if n]
    return sum(rates) / len(rates) if rates else 0.0


def best_threshold(rows: list[dict], current: float) -> float:
    """Highest balanced accuracy; ties go to the threshold nearest the current one."""
    top = max(r["balanced_accuracy"] for r in rows)
    candidates = [r["threshold"] for r in rows if r["balanced_accuracy"] == top]
    return min(candidates, key=lambda t: (abs(t - current), t))


def _top(result: RetrievalResult) -> float | None:
    return result.trace.reranked[0].score if result.trace.reranked else None


def fresh_db(path: Path) -> Database:
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)
    db = Database(path)
    migrate(db)
    return db


def score_questions(
    qa: list[QAItem],
    contracts: list[CuadContract],
    embedder: Embedder,
    reranker: Reranker,
    work_dir: Path,
    samples_dir: Path,
    progress: bool = False,
) -> dict[str, list[ScoredQuestion]]:
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    db = fresh_db(work_dir / "sweep_index.db")
    doc_ids = index_samples(db, [i.doc for i in qa], samples_dir, embedder)
    cuad = build_eval_index(db, contracts, embedder)
    config = RetrievalConfig()
    out: dict[str, list[ScoredQuestion]] = {"qa": [], "cuad": []}
    with db.session() as conn:
        bar = Progress(len(qa), "qa", every=10) if progress else None
        for item in qa:
            res = retrieve(conn, item.question, [doc_ids[item.doc]], config, embedder, reranker)
            out["qa"].append(ScoredQuestion(item.id, item.answerable, _top(res)))
            if bar:
                bar.step()
        bar = Progress(len(cuad), "cuad", every=100) if progress else None
        for q in cuad:
            res = retrieve(conn, q.query, [q.doc_id], config, embedder, reranker)
            out["cuad"].append(ScoredQuestion(q.id, q.answerable, _top(res)))
            if bar:
                bar.step()
    return out
