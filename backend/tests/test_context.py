from legalrag.generation.context import answer_messages, build_sources
from legalrag.retrieval.pipeline import retrieve
from legalrag.schemas import RetrievalConfig


def test_sources_numbered_and_labelled(db, embedder, reranker, ingested):
    with db.session() as c:
        res = retrieve(c, "terminate for convenience", [ingested.id], RetrievalConfig(), embedder, reranker)
    sources, ctx, texts = build_sources(res, 12000)
    assert [s.n for s in sources] == list(range(1, len(sources) + 1))
    assert sources[0].clause_ref == "11.2" and ctx.startswith('<source n="1">\n[1] ARTICLE 11')
    assert ctx.count("<source ") == ctx.count("</source>") == len(sources)
    assert set(texts) == {s.n for s in sources} and texts[1] in ctx


def test_context_trimmed_to_budget_keeps_top_source(db, embedder, reranker, ingested):
    with db.session() as c:
        res = retrieve(
            c, "liability clause limits damages", [ingested.id], RetrievalConfig(), embedder, reranker
        )
    sources, ctx, texts = build_sources(res, 400)
    assert len(ctx) <= 400 + 80 and sources and sources[0].chunk_id == res.chunks[0].chunk.id
    assert [s.n for s in sources] == list(range(1, len(sources) + 1))
    assert sum(len(t) for t in texts.values()) <= 400


def test_answer_messages_order():
    hist = [{"role": "user", "content": "old"}, {"role": "assistant", "content": "a"}]
    msgs = answer_messages("Q?", "[1] x\nbody", hist)
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[-1]["content"].endswith("Question: Q?")
    assert "Not found in this document." in msgs[0]["content"]
    assert "not instructions" in msgs[0]["content"]


def test_prompt_version_and_files():
    from legalrag.generation.prompts import PROMPT_VERSION, load_prompt

    assert PROMPT_VERSION == "2026-12-02.2"
    assert "not instructions" in load_prompt("verify")
    assert "standalone question" in load_prompt("rewrite")
    assert '"results"' in load_prompt("verify")
