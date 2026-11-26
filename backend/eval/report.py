"""Markdown and chart output for retrieval evaluations."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from eval.run import RetrievalReport

COLUMNS = [
    ("recall@1", "recall@1"),
    ("recall@3", "recall@3"),
    ("recall@5", "recall@5"),
    ("recall@10", "recall@10"),
    ("mrr", "MRR"),
    ("ndcg@5", "nDCG@5"),
]


def _fmt(value: float | None) -> str:
    return "–" if value is None else f"{value:.3f}"


def write_markdown(
    report: RetrievalReport, out_dir: Path, run_id: int | None, sha: str | None, today: date
) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    names = list(report.configs)
    lines = [
        f"# Retrieval evaluation — {report.dataset}",
        "",
        f"{report.n_contracts} contracts · {report.n_answerable} answerable questions scored · "
        f"{report.n_unanswerable} unanswerable (not scored) · run {run_id if run_id is not None else '–'}"
        f" · git {sha or '–'} · {today.isoformat()}",
        "",
        "## Overall",
        "",
        "| config | " + " | ".join(label for _, label in COLUMNS) + " | chars/query |",
        "|---|" + "---:|" * (len(COLUMNS) + 1),
    ]
    for name in names:
        res = report.configs[name]
        overall = res["overall"] or {}
        chars = res.get("avg_chars")
        lines.append(
            f"| {name} | " + " | ".join(_fmt(overall.get(k)) for k, _ in COLUMNS)
            + f" | {'–' if chars is None else f'{chars:,.0f}'} |"
        )
    if "hybrid_rrf_rerank_expand" in names:
        lines += [
            "",
            "hybrid_rrf_rerank_expand results also cover the sibling pieces of each matched "
            "clause, so they return more text per question (see chars/query).",
        ]
    lines += [
        "",
        f"![recall@5 and MRR by config]({today.isoformat()}-retrieval.png)",
        "",
        "## Recall@5 by clause type",
        "",
        "| clause type | n | " + " | ".join(names) + " | best |",
        "|---|---:|" + "---:|" * len(names) + "---|",
    ]
    categories = sorted(next(iter(report.configs.values()))["by_category"]) if names else []
    for cat in categories:
        cells, best, best_val = [], "–", -1.0
        n = report.configs[names[0]]["n_queries_by_category"][cat]
        for name in names:
            m = report.configs[name]["by_category"][cat]
            val = None if m is None else m["recall@5"]
            cells.append(_fmt(val))
            if val is not None and val > best_val:
                best, best_val = name, val
        lines.append(f"| {cat} | {n} | " + " | ".join(cells) + f" | {best} |")
    lines += [
        "",
        "Recall@k: share of the lawyer-marked answer text covered by the top k results. "
        "MRR: 1 / rank of the first result containing any answer text. nDCG@5: rank-discounted "
        "share of the answer text found in the top 5 (1.0 only when rank 1 covers all of it). "
        "chars/query: characters of context returned per question.",
        "",
    ]
    text = "\n".join(lines)
    path = out_dir / f"{today.isoformat()}-retrieval.md"
    path.write_text(text, encoding="utf-8")
    (out_dir / "latest.md").write_text(text, encoding="utf-8")
    return path


def write_chart(report: RetrievalReport, path: Path) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    names = list(report.configs)
    recall = [(report.configs[n]["overall"] or {}).get("recall@5", 0.0) for n in names]
    mrr = [(report.configs[n]["overall"] or {}).get("mrr", 0.0) for n in names]
    x = range(len(names))
    fig, ax = plt.subplots(figsize=(8, 4), dpi=120)
    width = 0.38
    ax.bar([i - width / 2 for i in x], recall, width, label="recall@5", color="#1f7a6b")
    ax.bar([i + width / 2 for i in x], mrr, width, label="MRR", color="#c9a227")
    ax.set_xticks(list(x), names, rotation=15, ha="right", fontsize=8)
    ax.set_ylim(0, 1)
    ax.set_title(f"Retrieval on {report.dataset}")
    ax.grid(axis="y", alpha=0.3)
    ax.legend(frameon=False)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path
