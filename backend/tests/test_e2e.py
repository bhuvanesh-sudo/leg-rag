import dataclasses
import json
import re
from pathlib import Path

import pytest

from eval.datasets.cuad import load_cuad
from eval.datasets.qa import QAItem
from eval.e2e import ProviderLimit, build_questions, checkpoint_key, run_e2e, verifier_sanity
from eval.run import main
from legalrag.config import Settings, get_settings
from legalrag.generation.answer import AnswerDeps
from legalrag.generation.llm import LLMError
from tests.fakes import FakeLLM, HashEmbedder, OverlapReranker

MINI = Path(__file__).parent / "fixtures" / "cuad_mini.json"
SAMPLES_DIR = Path(__file__).parents[1] / "samples"
QA = [
    QAItem("s-1", "supply_agreement.pdf", "How long does this agreement last?",
           "Ten years, renewing automatically.", ["This agreement is for a term of ten (10) years."], True),
    QAItem("s-2", "supply_agreement.pdf", "What interest is charged on late payments?",
           "Not found in this document.", [], False),
]


def responder(messages, model):
    system, user = messages[0]["content"], messages[-1]["content"]
    if '"verdict"' in system and '"results"' not in system:
        return json.dumps({"verdict": "correct"})
    if '"results"' in system:
        source = re.search(r'<source n="1">\n(.*?)\n</source>', user, re.S).group(1)
        quote = " ".join(source.split()[:8])
        return json.dumps({"results": [{"id": 0, "verdict": "supported", "quote": quote}]})
    return "Either party may end this agreement for any reason [1]."


@pytest.fixture
def small_setup(tmp_path):
    embedder = HashEmbedder()
    db, qs = build_questions(QA, load_cuad(MINI), embedder, tmp_path / "work", SAMPLES_DIR, n_cuad=2)
    deps = AnswerDeps(
        Settings(data_dir=tmp_path / "data", abstain_threshold=0.0),
        embedder, OverlapReranker(), FakeLLM(responder),
    )
    return db, qs, deps


def test_build_questions_mix(small_setup):
    _, qs, _ = small_setup
    assert [q.kind for q in qs] == ["qa", "qa", "cuad", "cuad"]
    cuad = [q for q in qs if q.kind == "cuad"]
    assert sorted(q.answerable for q in cuad) == [False, True]
    assert all(q.chunk_spans for q in cuad)


def test_run_writes_one_line_per_question(tmp_path, small_setup):
    db, qs, deps = small_setup
    recs = run_e2e(db, qs, deps, tmp_path / "ck.jsonl")
    lines = (tmp_path / "ck.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(recs) == len(lines) == len(qs) and {r["id"] for r in recs} == {q.id for q in qs}
    qa1 = next(r for r in recs if r["id"] == "s-1")
    assert qa1["correctness"] == 1.0 and qa1["total_claims"] == 1 and qa1["supported"] == 1


def test_resume_skips_finished_and_counts_once(tmp_path, small_setup):
    db, qs, deps = small_setup
    run_e2e(db, qs[:2], deps, tmp_path / "ck.jsonl")
    calls_before = len(deps.llm.calls)
    recs = run_e2e(db, qs, deps, tmp_path / "ck.jsonl")
    assert len(recs) == len(qs) and len({r["id"] for r in recs}) == len(qs)
    later = deps.llm.calls[calls_before:]
    assert later and all(qs[0].question not in str(m) for _, m, _ in later)


def test_rate_limit_stops_with_exit_3(tmp_path, small_setup):
    db, qs, deps = small_setup
    deps.llm.fail_with = LLMError(
        "rate_limited", "The LLM provider's usage limit is reached. Try again in about 60 minutes."
    )
    with pytest.raises(ProviderLimit):
        run_e2e(db, qs, deps, tmp_path / "ck.jsonl")
    ck = tmp_path / "ck.jsonl"
    assert not ck.exists() or ck.read_text(encoding="utf-8") == ""


def test_checkpoint_key_changes_with_config(small_setup):
    _, qs, deps = small_setup
    a = checkpoint_key(deps.settings, qs)
    b = checkpoint_key(deps.settings.model_copy(update={"answer_model": "other"}), qs)
    c = checkpoint_key(deps.settings, qs[:-1])
    assert len({a, b, c}) == 3 and a == checkpoint_key(deps.settings, qs)


def test_verifier_sanity_flags_planted_errors(tmp_path, small_setup):
    db, qs, deps = small_setup
    recs = run_e2e(db, qs, deps, tmp_path / "ck.jsonl")
    deps.llm.responder = lambda m, model: json.dumps(
        {"results": [{"id": 0, "verdict": "unsupported", "quote": ""}]}
    )
    out = verifier_sanity(recs, deps.llm, deps.settings.utility_model)
    assert out["n"] >= 1 and out["rate"] == 1.0


def test_cli_e2e(tmp_path, monkeypatch):
    qa_file = tmp_path / "qa.json"
    qa_file.write_text(json.dumps({"version": 1, "items": [q.__dict__ for q in QA]}), encoding="utf-8")
    monkeypatch.setattr("eval.datasets.qa.QA_FILE", qa_file)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ABSTAIN_THRESHOLD", "0")
    get_settings.cache_clear()
    try:
        code = main(["e2e", "--qa-only"], HashEmbedder(), OverlapReranker(), FakeLLM(responder))
    finally:
        get_settings.cache_clear()
    assert code == 0
    report = next((tmp_path / "eval" / "reports").glob("*-e2e.md")).read_text(encoding="utf-8")
    assert "Faithfulness" in report and "Abstention accuracy" in report


def limited_verifier(messages, model):
    if '"results"' in messages[0]["content"]:
        raise LLMError("rate_limited", "The LLM provider's usage limit is reached. Try again in about 60 minutes.")
    return responder(messages, model)


def test_verifier_limit_stops_without_saving(tmp_path, small_setup):
    db, qs, deps = small_setup
    deps.llm.responder = limited_verifier
    with pytest.raises(ProviderLimit):
        run_e2e(db, qs, deps, tmp_path / "ck.jsonl")
    ck = tmp_path / "ck.jsonl"
    assert not ck.exists() or ck.read_text(encoding="utf-8") == ""


def test_sanity_check_stops_on_limit(tmp_path, small_setup):
    db, qs, deps = small_setup
    recs = run_e2e(db, qs, deps, tmp_path / "ck.jsonl")
    deps.llm.responder = limited_verifier
    with pytest.raises(ProviderLimit):
        verifier_sanity(recs, deps.llm, deps.settings.utility_model)


def test_records_use_the_text_the_model_saw(tmp_path, small_setup):
    db, qs, deps = small_setup
    deps.settings = deps.settings.model_copy(update={"context_char_budget": 1500})
    recs = run_e2e(db, qs, deps, tmp_path / "ck.jsonl")
    assert all(sum(len(t) for t in r["source_texts"].values()) <= 1500 for r in recs)


def test_errors_are_retried_and_repeated_errors_stop(tmp_path, small_setup):
    db, qs, deps = small_setup
    deps.llm.fail_with = LLMError("provider_error", "The LLM provider returned 401: bad key")
    with pytest.raises(ProviderLimit, match="keeps failing"):
        run_e2e(db, qs, deps, tmp_path / "ck.jsonl")
    lines = (tmp_path / "ck.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and all('"error"' in line for line in lines)
    deps.llm.fail_with = None
    recs = run_e2e(db, qs, deps, tmp_path / "ck.jsonl")
    assert len(recs) == len(qs) and not any("error" in r for r in recs)


def test_empty_answer_is_an_error(tmp_path, small_setup):
    db, qs, deps = small_setup
    deps.llm.responder = lambda m, model: "" if '"results"' not in m[0]["content"] else responder(m, model)
    recs = run_e2e(db, qs[:1], deps, tmp_path / "ck.jsonl")
    assert recs[0]["error"] == "empty_answer"


def test_judge_failures_are_counted(tmp_path, small_setup):
    db, qs, deps = small_setup

    def judge_breaks(messages, model):
        if '"verdict"' in messages[0]["content"] and '"results"' not in messages[0]["content"]:
            return ""
        return responder(messages, model)

    deps.llm.responder = judge_breaks
    rec = run_e2e(db, qs[:1], deps, tmp_path / "ck.jsonl")[0]
    assert rec["correctness"] is None and rec["judge_error"] is True


def test_judge_verdict_case_insensitive(tmp_path, small_setup):
    db, qs, deps = small_setup
    deps.llm.responder = lambda m, model: (
        json.dumps({"verdict": "Correct"})
        if '"verdict"' in m[0]["content"] and '"results"' not in m[0]["content"] else responder(m, model)
    )
    assert run_e2e(db, qs[:1], deps, tmp_path / "ck.jsonl")[0]["correctness"] == 1.0


def test_unknown_citations_count_against_precision(tmp_path, small_setup):
    db, qs, deps = small_setup
    deps.llm.responder = lambda m, model: (
        "Either party may end this agreement for any reason [1]. It also renews every single year [9]."
        if '"results"' not in m[0]["content"] and '"verdict"' not in m[0]["content"] else responder(m, model)
    )
    rec = run_e2e(db, qs[:1], deps, tmp_path / "ck.jsonl")[0]
    assert rec["precision"] is not None and rec["precision"] <= 0.5


def test_checkpoint_key_covers_content_and_settings(small_setup):
    _, qs, deps = small_setup
    base = checkpoint_key(deps.settings, qs)
    changed = [dataclasses.replace(qs[0], gold_quotes=["different"])] + qs[1:]
    assert checkpoint_key(deps.settings, changed) != base
    assert checkpoint_key(deps.settings.model_copy(update={"llm_reasoning_effort": "medium"}), qs) != base
    assert checkpoint_key(deps.settings.model_copy(update={"max_answer_tokens": 99}), qs) != base


def test_cli_exit_codes_for_failures(tmp_path, monkeypatch):
    qa_file = tmp_path / "qa.json"
    qa_file.write_text(json.dumps({"version": 1, "items": [q.__dict__ for q in QA]}), encoding="utf-8")
    monkeypatch.setattr("eval.datasets.qa.QA_FILE", qa_file)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ABSTAIN_THRESHOLD", "0")
    get_settings.cache_clear()
    broken = FakeLLM(responder, fail_with=LLMError("provider_error", "The LLM provider returned 500: x"))
    limited = FakeLLM(limited_verifier)
    try:
        assert main(["e2e", "--qa-only"], HashEmbedder(), OverlapReranker(), broken) == 1
        assert not (tmp_path / "eval" / "reports").exists()
        assert main(["e2e", "--qa-only"], HashEmbedder(), OverlapReranker(), limited) == 3
    finally:
        get_settings.cache_clear()
