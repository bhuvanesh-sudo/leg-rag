"""Retrieval evaluation on CUAD.

    python -m eval.run retrieval [--configs NAME,NAME] [--contracts N] [--limit N] [--dataset PATH]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from eval.datasets.cuad import CuadContract, download_cuad, filter_titles, load_cuad
from eval.index import build_eval_index
from eval.metrics import aggregate, score_query
from eval.report import write_chart, write_markdown
from legalrag.config import get_settings
from legalrag.db import Database, migrate
from legalrag.eval_runs import insert_eval_run
from legalrag.ingest.chunker import MAX_CHARS, OVERLAP
from legalrag.retrieval.embedder import Embedder
from legalrag.retrieval.pipeline import retrieve
from legalrag.retrieval.rerank import Reranker
from legalrag.schemas import RetrievalConfig

SUBSET_FILE = Path(__file__).parent / "datasets" / "cuad_subset.json"
CACHE_DIR = Path("eval/.cache")
REPORTS_DIR = Path("eval/reports")

NAMED_CONFIGS: dict[str, RetrievalConfig] = {
    "bm25": RetrievalConfig(
        use_dense=False, fusion="none", rerank=False, expand_siblings=False, final_k=10
    ),
    "dense": RetrievalConfig(
        use_bm25=False, fusion="none", rerank=False, expand_siblings=False, final_k=10
    ),
    "hybrid_rrf": RetrievalConfig(rerank=False, expand_siblings=False, final_k=10),
    "hybrid_rrf_rerank": RetrievalConfig(expand_siblings=False, final_k=10),
    "hybrid_rrf_rerank_expand": RetrievalConfig(final_k=10),
}


class RetrievalReport(BaseModel):
    dataset: str
    n_contracts: int
    n_answerable: int
    n_unanswerable: int
    configs: dict[str, dict]


def run_retrieval_eval(
    contracts: list[CuadContract],
    configs: dict[str, RetrievalConfig],
    embedder: Embedder,
    reranker: Reranker | None,
    work_dir: Path,
    limit: int | None = None,
    dataset: str = "cuad-test",
) -> RetrievalReport:
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    db_path = work_dir / "eval_index.db"
    for suffix in ("", "-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    db = Database(db_path)
    migrate(db)
    queries = build_eval_index(db, contracts, embedder)
    answerable = [q for q in queries if q.answerable]
    n_unanswerable = len(queries) - len(answerable)
    if limit is not None:
        answerable = answerable[:limit]
    categories = sorted({q.category for q in queries})

    results: dict[str, dict] = {}
    with db.session() as conn:
        for name, config in configs.items():
            per_cat: dict[str, list[dict[str, float]]] = defaultdict(list)
            scores, chars = [], []
            for q in answerable:
                res = retrieve(conn, q.query, [q.doc_id], config, embedder, reranker)
                ranked = [
                    [s for cid in (r.chunk.id, *r.sibling_ids) for s in q.chunk_spans[cid]]
                    for r in res.chunks
                ]
                s = score_query(ranked, q.answers)
                scores.append(s)
                per_cat[q.category].append(s)
                chars.append(sum(len(r.context) for r in res.chunks))
            results[name] = {
                "overall": aggregate(scores),
                "avg_chars": sum(chars) / len(chars) if chars else None,
                "by_category": {c: aggregate(per_cat.get(c, [])) for c in categories},
                "n_queries_by_category": {c: len(per_cat.get(c, [])) for c in categories},
            }
    return RetrievalReport(
        dataset=dataset,
        n_contracts=len(contracts),
        n_answerable=len(answerable),
        n_unanswerable=n_unanswerable,
        configs=results,
    )


def git_sha(cwd: Path) -> str | None:
    try:
        out = subprocess.run(
            ["git", "describe", "--always", "--dirty", "--abbrev=7"],
            cwd=cwd, capture_output=True, text=True, timeout=10, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _load_contracts(args: argparse.Namespace) -> tuple[list[CuadContract], str]:
    if args.dataset:
        path = Path(args.dataset)
        return load_cuad(path), path.stem
    titles = json.loads(SUBSET_FILE.read_text(encoding="utf-8"))["titles"]
    if args.contracts:
        titles = titles[: args.contracts]
    contracts = filter_titles(load_cuad(download_cuad(CACHE_DIR)), titles)
    return contracts, f"cuad-test-{len(titles)}"


def _print_table(report: RetrievalReport) -> None:
    keys = ["recall@1", "recall@3", "recall@5", "recall@10", "mrr", "ndcg@5"]
    print(f"{'config':<26}" + "".join(f"{k:>11}" for k in keys))
    for name, res in report.configs.items():
        overall = res["overall"] or {}
        print(f"{name:<26}" + "".join(f"{overall.get(k, float('nan')):>11.3f}" for k in keys))


def main(
    argv: list[str] | None = None,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.run")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("retrieval", help="Compare retrieval configurations on CUAD")
    p.add_argument("--configs", default=",".join(NAMED_CONFIGS))
    p.add_argument("--contracts", type=int, default=None)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--dataset", default=None, help="Path to a CUAD-format JSON file")
    args = parser.parse_args(argv)

    names = [n.strip() for n in args.configs.split(",") if n.strip()]
    for n in names:
        if n not in NAMED_CONFIGS:
            print(f"Unknown config: {n}. Choose from: {', '.join(NAMED_CONFIGS)}", file=sys.stderr)
            return 2
    configs = {n: NAMED_CONFIGS[n] for n in names}

    settings = get_settings()
    contracts, dataset = _load_contracts(args)
    if embedder is None:
        from legalrag.retrieval.embedder import BgeEmbedder

        embedder = BgeEmbedder(settings.embed_model)
    if reranker is None and any(c.rerank for c in configs.values()):
        from legalrag.retrieval.rerank import CrossEncoderReranker

        reranker = CrossEncoderReranker(settings.rerank_model)

    report = run_retrieval_eval(
        contracts, configs, embedder, reranker, CACHE_DIR, args.limit, dataset
    )

    app_db = Database(settings.db_path)
    migrate(app_db)
    sha = git_sha(Path.cwd())
    with app_db.session() as conn:
        run = insert_eval_run(
            conn,
            kind="retrieval",
            dataset=dataset,
            config={
                "configs": {n: c.model_dump() for n, c in configs.items()},
                "embed_model": settings.embed_model,
                "rerank_model": settings.rerank_model,
                "chunker": {"max_chars": MAX_CHARS, "overlap": OVERLAP},
            },
            metrics=report.model_dump(),
            git_sha=sha,
        )
    today = date.today()
    write_chart(report, REPORTS_DIR / f"{today.isoformat()}-retrieval.png")
    md = write_markdown(report, REPORTS_DIR, run.id, sha, today)
    _print_table(report)
    print(f"\nRun {run.id} saved. Report: {md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
