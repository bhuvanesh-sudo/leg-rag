import subprocess
from datetime import date
from pathlib import Path

import pytest

from eval.datasets.cuad import load_cuad
from eval.report import write_chart, write_markdown
from eval.run import NAMED_CONFIGS, git_sha, main, run_retrieval_eval
from legalrag.config import get_settings
from legalrag.db import Database
from legalrag.documents import list_documents
from legalrag.eval_runs import list_eval_runs

MINI = Path(__file__).parent / "fixtures" / "cuad_mini.json"


@pytest.fixture(autouse=True)
def _clear_settings():
    yield
    get_settings.cache_clear()


def test_run_produces_all_configs(tmp_path, embedder, reranker):
    rep = run_retrieval_eval(load_cuad(MINI), NAMED_CONFIGS, embedder, reranker, tmp_path)
    assert list(rep.configs) == list(NAMED_CONFIGS)
    for res in rep.configs.values():
        assert all(0.0 <= v <= 1.0 for v in res["overall"].values())
    assert rep.configs["bm25"]["overall"]["recall@10"] > 0
    assert rep.n_answerable + rep.n_unanswerable == 82 and rep.n_contracts == 2
    assert all(res["avg_chars"] > 0 for res in rep.configs.values())
    expand, plain = rep.configs["hybrid_rrf_rerank_expand"], rep.configs["hybrid_rrf_rerank"]
    assert expand["avg_chars"] >= plain["avg_chars"]


def test_unanswerable_counted_not_scored(tmp_path, embedder):
    rep = run_retrieval_eval(
        load_cuad(MINI), {"bm25": NAMED_CONFIGS["bm25"]}, embedder, None, tmp_path
    )
    by_cat = rep.configs["bm25"]["by_category"]
    counts = rep.configs["bm25"]["n_queries_by_category"]
    assert any(v is None for v in by_cat.values())
    assert all((by_cat[c] is None) == (counts[c] == 0) for c in by_cat)
    assert sum(counts.values()) == rep.n_answerable


def test_markdown_and_chart(tmp_path, embedder, reranker):
    rep = run_retrieval_eval(load_cuad(MINI), NAMED_CONFIGS, embedder, reranker, tmp_path)
    md = write_markdown(rep, tmp_path, run_id=7, sha="abc1234", today=date(2026, 11, 27))
    text = md.read_text(encoding="utf-8")
    assert md.name == "2026-11-27-retrieval.md"
    assert (tmp_path / "latest.md").read_text(encoding="utf-8") == text
    assert "| recall@1 | recall@3 | recall@5 | recall@10 | MRR | nDCG@5 | chars/query |" in text
    assert "hybrid_rrf_rerank_expand results also cover the sibling pieces" in text
    assert all(f"| {n} |" in text for n in NAMED_CONFIGS) and "abc1234" in text
    png = write_chart(rep, tmp_path / "chart.png")
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def _cli_env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()


def test_cli_end_to_end_with_injected_models(tmp_path, monkeypatch, embedder, reranker):
    _cli_env(tmp_path, monkeypatch)
    argv = ["retrieval", "--dataset", str(MINI), "--configs", "bm25,hybrid_rrf_rerank"]
    assert main(argv, embedder, reranker) == 0
    reports = list((tmp_path / "eval" / "reports").iterdir())
    assert any(p.name.endswith("-retrieval.md") for p in reports)
    assert any(p.name.endswith("-retrieval.png") for p in reports)
    with Database(tmp_path / "data" / "legalrag.db").session() as c:
        [run] = list_eval_runs(c)
    assert run.dataset == "cuad_mini"
    assert set(run.config["configs"]) == {"bm25", "hybrid_rrf_rerank"}
    assert run.config["embed_model"] == "BAAI/bge-small-en-v1.5"
    assert run.config["rerank_model"] == "cross-encoder/ms-marco-MiniLM-L-6-v2"


def test_run_leaves_app_documents_untouched(tmp_path, monkeypatch, embedder, reranker):
    _cli_env(tmp_path, monkeypatch)
    main(["retrieval", "--dataset", str(MINI), "--configs", "bm25"], embedder, reranker)
    with Database(tmp_path / "data" / "legalrag.db").session() as c:
        assert list_documents(c) == []


def test_unknown_config_exits_2(capsys, embedder, reranker):
    assert main(["retrieval", "--dataset", str(MINI), "--configs", "bogus"], embedder, reranker) == 2
    assert "Unknown config: bogus. Choose from: bm25, dense" in capsys.readouterr().err


def test_git_sha_missing_is_none(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")
    assert git_sha(tmp_path) is None


def test_git_sha_marks_uncommitted_changes(tmp_path):
    def git(*args):
        subprocess.run(
            ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
            cwd=tmp_path, check=True, capture_output=True,
        )

    git("init")
    (tmp_path / "f.txt").write_text("a")
    git("add", "f.txt")
    git("commit", "-m", "c")
    clean = git_sha(tmp_path)
    (tmp_path / "f.txt").write_text("b")
    assert clean and not clean.endswith("-dirty") and git_sha(tmp_path) == f"{clean}-dirty"
