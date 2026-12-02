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

from eval.abstain import best_threshold, score_questions, sweep, thresholds
from eval.datasets.cuad import CuadContract, download_cuad, filter_titles, load_cuad
from eval.datasets.qa import load_qa
from eval.e2e import (
    ProviderLimit,
    build_questions,
    checkpoint_key,
    read_checkpoint,
    run_e2e,
    verifier_sanity,
)
from eval.e2e_metrics import aggregate_e2e
from eval.index import build_eval_index
from eval.metrics import aggregate, score_query
from eval.progress import Progress
from eval.report import write_chart, write_e2e_markdown, write_markdown, write_sweep_markdown
from legalrag.config import get_settings
from legalrag.db import Database, migrate
from legalrag.eval_runs import insert_eval_run
from legalrag.generation.prompts import PROMPT_VERSION
from legalrag.ingest.chunker import MAX_CHARS, OVERLAP
from legalrag.retrieval.embedder import Embedder
from legalrag.retrieval.pipeline import retrieve
from legalrag.retrieval.rerank import Reranker
from legalrag.schemas import RetrievalConfig

SUBSET_FILE = Path(__file__).parent / "datasets" / "cuad_subset.json"
CACHE_DIR = Path("eval/.cache")
REPORTS_DIR = Path("eval/reports")
SAMPLES_DIR = Path(__file__).parents[1] / "samples"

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
    progress: bool = False,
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
            bar = Progress(len(answerable), name, every=25) if progress else None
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
                if bar:
                    bar.step()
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


def _embedder(settings, embedder: Embedder | None) -> Embedder:
    if embedder is not None:
        return embedder
    from legalrag.retrieval.embedder import BgeEmbedder

    return BgeEmbedder(settings.embed_model)


def _reranker(settings, reranker: Reranker | None) -> Reranker:
    if reranker is not None:
        return reranker
    from legalrag.retrieval.rerank import CrossEncoderReranker

    return CrossEncoderReranker(settings.rerank_model)


def _save_run(settings, kind: str, dataset: str, config: dict, metrics: dict):
    app_db = Database(settings.db_path)
    migrate(app_db)
    sha = git_sha(Path.cwd())
    with app_db.session() as conn:
        run = insert_eval_run(
            conn, kind=kind, dataset=dataset, config=config, metrics=metrics, git_sha=sha
        )
    return run, sha


def _cmd_retrieval(args, embedder, reranker) -> int:
    names = [n.strip() for n in args.configs.split(",") if n.strip()]
    for n in names:
        if n not in NAMED_CONFIGS:
            print(f"Unknown config: {n}. Choose from: {', '.join(NAMED_CONFIGS)}", file=sys.stderr)
            return 2
    configs = {n: NAMED_CONFIGS[n] for n in names}

    settings = get_settings()
    contracts, dataset = _load_contracts(args)
    embedder = _embedder(settings, embedder)
    if any(c.rerank for c in configs.values()):
        reranker = _reranker(settings, reranker)

    report = run_retrieval_eval(
        contracts, configs, embedder, reranker, CACHE_DIR, args.limit, dataset, progress=True
    )
    run, sha = _save_run(
        settings,
        "retrieval",
        dataset,
        {
            "configs": {n: c.model_dump() for n, c in configs.items()},
            "embed_model": settings.embed_model,
            "rerank_model": settings.rerank_model,
            "chunker": {"max_chars": MAX_CHARS, "overlap": OVERLAP},
        },
        report.model_dump(),
    )
    today = date.today()
    write_chart(report, REPORTS_DIR / f"{today.isoformat()}-retrieval.png")
    md = write_markdown(report, REPORTS_DIR, run.id, sha, today)
    _print_table(report)
    print(f"\nRun {run.id} saved. Report: {md}")
    return 0


def _cmd_sweep(args, embedder, reranker) -> int:
    settings = get_settings()
    contracts, cuad_label = _load_contracts(args)
    qa = load_qa()
    embedder = _embedder(settings, embedder)
    reranker = _reranker(settings, reranker)
    scored = score_questions(
        qa, contracts, embedder, reranker, CACHE_DIR, SAMPLES_DIR, progress=True
    )
    ts = thresholds()
    sets = {
        "qa": scored["qa"],
        "cuad": scored["cuad"],
        "combined": scored["qa"] + scored["cuad"],
    }
    rows = {name: sweep(qs, ts) for name, qs in sets.items()}
    best = {name: best_threshold(r, settings.abstain_threshold) for name, r in rows.items()}
    counts = {
        name: {"n": len(qs), "answerable": sum(q.answerable for q in qs)}
        for name, qs in sets.items()
    }
    dataset = f"qa{len(qa)}+{cuad_label}"
    run, sha = _save_run(
        settings,
        "sweep",
        dataset,
        {
            "current_threshold": settings.abstain_threshold,
            "embed_model": settings.embed_model,
            "rerank_model": settings.rerank_model,
        },
        {"rows": rows, "best": best, "counts": counts},
    )
    md = write_sweep_markdown(
        rows, best, counts, settings.abstain_threshold, dataset, REPORTS_DIR, run.id, sha,
        date.today(),
    )
    for name in sets:
        acc = next(r["balanced_accuracy"] for r in rows[name] if r["threshold"] == best[name])
        print(f"{name:<9} best threshold {best[name]:>5}  balanced accuracy {acc:.3f}")
    print(f"\nRun {run.id} saved. Report: {md}")
    return 0


def _cmd_e2e(args, embedder, reranker, llm) -> int:
    from legalrag.api.app import _build_llm
    from legalrag.generation.answer import AnswerDeps

    settings = get_settings()
    if llm is None:
        try:
            llm = _build_llm(settings)
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    qa = [] if args.cuad_only else load_qa()
    contracts, cuad_label = ([], "none") if args.qa_only else _load_contracts(args)
    embedder = _embedder(settings, embedder)
    reranker = _reranker(settings, reranker)
    db, questions = build_questions(
        qa, contracts, embedder, CACHE_DIR, SAMPLES_DIR, args.cuad, args.qa_only, args.cuad_only
    )
    if not questions:
        print("No questions selected.", file=sys.stderr)
        return 2
    checkpoint = CACHE_DIR / f"e2e-{checkpoint_key(settings, questions, SAMPLES_DIR)}.jsonl"
    if args.fresh:
        checkpoint.unlink(missing_ok=True)
    deps = AnswerDeps(settings, embedder, reranker, llm)
    try:
        records = run_e2e(db, questions, deps, checkpoint, progress=True)
    except ProviderLimit as exc:
        done = len(read_checkpoint(checkpoint))
        print(
            f"{exc.message} Progress is saved ({done}/{len(questions)}). "
            "Run the same command again later to continue.",
            file=sys.stderr,
        )
        return 3
    valid = [r for r in records if "error" not in r]
    if not valid:
        print("No question was answered successfully, so there is nothing to report.",
              file=sys.stderr)
        return 1
    try:
        sanity = verifier_sanity(valid, llm, settings.utility_model)
    except ProviderLimit as exc:
        print(f"{exc.message} All answers are saved; run the same command again later to "
              "finish the sanity check and write the report.", file=sys.stderr)
        return 3
    metrics = {
        "overall": aggregate_e2e(valid),
        "qa": aggregate_e2e([r for r in valid if r["kind"] == "qa"]),
        "cuad": aggregate_e2e([r for r in valid if r["kind"] == "cuad"]),
        "errors": len(records) - len(valid),
        "sanity": sanity,
    }
    n_qa = sum(q.kind == "qa" for q in questions)
    dataset = f"qa{n_qa}+{cuad_label}:{len(questions) - n_qa}"
    config = {
        "answer_model": settings.answer_model,
        "utility_model": settings.utility_model,
        "reasoning_effort": settings.llm_reasoning_effort,
        "prompt_version": PROMPT_VERSION,
        "abstain_threshold": settings.abstain_threshold,
        "context_char_budget": settings.context_char_budget,
        "embed_model": settings.embed_model,
        "rerank_model": settings.rerank_model,
    }
    run, sha = _save_run(settings, "e2e", dataset, config, metrics)
    md = write_e2e_markdown(metrics, config, dataset, REPORTS_DIR, run.id, sha, date.today())
    overall = metrics["overall"]
    for key in ("faithfulness", "citation_precision", "citation_recall",
                "abstention_accuracy", "answer_correctness"):
        value = overall[key]
        print(f"{key:<20} {'–' if value is None else f'{value:.3f}'}")
    print(f"\nRun {run.id} saved. Report: {md}")
    return 0


def main(
    argv: list[str] | None = None,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
    llm=None,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.run")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("retrieval", help="Compare retrieval configurations on CUAD")
    p.add_argument("--configs", default=",".join(NAMED_CONFIGS))
    p.add_argument("--contracts", type=int, default=None)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--dataset", default=None, help="Path to a CUAD-format JSON file")
    p = sub.add_parser("sweep", help="Pick the abstain threshold from retrieval scores (no LLM)")
    p.add_argument("--contracts", type=int, default=None)
    p.add_argument("--dataset", default=None, help="Path to a CUAD-format JSON file")
    p = sub.add_parser("e2e", help="Evaluate whole answers (uses the LLM; resumable)")
    p.add_argument("--cuad", type=int, default=40, help="Number of CUAD questions (default 40)")
    p.add_argument("--qa-only", action="store_true")
    p.add_argument("--cuad-only", action="store_true")
    p.add_argument("--fresh", action="store_true", help="Discard saved progress and start over")
    p.add_argument("--contracts", type=int, default=None)
    p.add_argument("--dataset", default=None, help="Path to a CUAD-format JSON file")
    args = parser.parse_args(argv)
    if args.command == "retrieval":
        return _cmd_retrieval(args, embedder, reranker)
    if args.command == "sweep":
        return _cmd_sweep(args, embedder, reranker)
    if args.qa_only and args.cuad_only:
        print("Choose at most one of --qa-only and --cuad-only.", file=sys.stderr)
        return 2
    return _cmd_e2e(args, embedder, reranker, llm)


if __name__ == "__main__":
    raise SystemExit(main())
