from legalrag.config import Settings
from legalrag.generation.answer import AnswerDeps, answer_events
from legalrag.generation.llm import LLMError
from legalrag.generation.rewrite import rewrite_question
from tests.fakes import FakeLLM, HashEmbedder, OverlapReranker, scripted


def make_deps(tmp_path, llm, abstain_threshold):
    return AnswerDeps(
        Settings(data_dir=tmp_path, abstain_threshold=abstain_threshold),
        HashEmbedder(), OverlapReranker(), llm,
    )


def test_full_answer_event_sequence(db, ingested, tmp_path):
    deps = make_deps(tmp_path, FakeLLM(scripted()), abstain_threshold=0.0)
    with db.session() as c:
        evs = list(answer_events(c, "can either party terminate for convenience", [ingested.id], [], deps))
    names = [e for e, _ in evs]
    assert names[0] == "token" and names[-3:] == ["sources", "verification", "done"]
    text = "".join(d["text"] for e, d in evs if e == "token")
    assert text == "Either party may terminate for any reason [1]."
    ver = next(d for e, d in evs if e == "verification")
    assert ver["supported"] == 1 and ver["total"] == 1
    assert next(d for e, d in evs if e == "sources")["sources"][0]["clause_ref"] == "11.2"
    result = evs[-1][1]["result"]
    assert result["answer"] == text and result["trace"]["reranked"]


def test_abstains_below_threshold_without_answer_call(db, ingested, tmp_path):
    llm = FakeLLM(scripted())
    deps = make_deps(tmp_path, llm, abstain_threshold=99.0)
    with db.session() as c:
        evs = list(answer_events(c, "who is the CEO's favourite colour", [ingested.id], [], deps))
    assert "".join(d["text"] for e, d in evs if e == "token") == "Not found in this document."
    assert 1 <= len(next(d for e, d in evs if e == "sources")["sources"]) <= 3
    assert next(d for e, d in evs if e == "verification")["total"] == 0
    assert all(model != deps.settings.answer_model for model, _, _ in llm.calls)


def test_followup_uses_rewritten_query(db, ingested, tmp_path):
    llm = FakeLLM(scripted())
    deps = make_deps(tmp_path, llm, abstain_threshold=0.0)
    hist = [
        {"role": "user", "content": "Tell me about termination"},
        {"role": "assistant", "content": "..."},
    ]
    with db.session() as c:
        evs = list(answer_events(c, "what about convenience?", [ingested.id], hist, deps))
    result = next(d for e, d in evs if e == "done")["result"]
    assert result["rewritten_query"] == "Can Northwind terminate for convenience?"


def test_rewrite_failure_falls_back_to_question():
    llm = FakeLLM(lambda m, model: "", fail_with=LLMError("timeout", "slow"))
    history = [{"role": "user", "content": "x"}]
    assert rewrite_question("what about convenience?", history, llm, "small") == "what about convenience?"


def test_no_history_skips_rewrite_call():
    llm = FakeLLM(scripted())
    assert rewrite_question("q?", [], llm, "small") == "q?" and llm.calls == []


def test_llm_failure_emits_error_and_saves_nothing(db, ingested, tmp_path):
    def respond(messages, model):
        raise LLMError("rate_limited", "The LLM provider is rate limiting requests. Wait a minute and try again.")

    deps = make_deps(tmp_path, FakeLLM(respond), abstain_threshold=0.0)
    with db.session() as c:
        evs = list(answer_events(c, "terminate for convenience", [ingested.id], [], deps))
    names = [e for e, _ in evs]
    assert names[-1] == "error" and "done" not in names
    assert evs[-1][1]["code"] == "rate_limited"


def test_done_carries_shown_texts_coverage_and_verify_errors(db, ingested, tmp_path):
    def respond(messages, model):
        if '"results"' in messages[0]["content"]:
            raise LLMError("rate_limited", "limit")
        return scripted()(messages, model)

    deps = make_deps(tmp_path, FakeLLM(respond), abstain_threshold=0.0)
    with db.session() as c:
        evs = list(answer_events(c, "can either party terminate for convenience", [ingested.id], [], deps))
    result = evs[-1][1]["result"]
    assert result["verify_errors"] == ["rate_limited"]
    assert set(result["source_texts"]) == {str(s["n"]) for s in result["sources"]}
    assert all(s["covers"] and s["chunk_id"] in s["covers"] for s in result["sources"])
    assert sum(len(t) for t in result["source_texts"].values()) <= deps.settings.context_char_budget
