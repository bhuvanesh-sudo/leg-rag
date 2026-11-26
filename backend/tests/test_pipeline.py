import pytest

from legalrag.retrieval.pipeline import retrieve
from legalrag.schemas import RetrievalConfig


def test_default_pipeline_finds_clause_and_fills_trace(db, embedder, reranker, ingested):
    with db.session() as c:
        r = retrieve(
            c, "can either party terminate for convenience", [ingested.id],
            RetrievalConfig(), embedder, reranker,
        )
    assert r.chunks[0].chunk.clause_ref == "11.2"
    assert len(r.chunks) <= 5
    assert r.trace.bm25 and r.trace.dense and r.trace.fused and r.trace.reranked
    assert [x.chunk.id for x in r.chunks] == [h.chunk_id for h in r.trace.reranked]


@pytest.mark.parametrize(
    "cfg",
    [
        RetrievalConfig(use_dense=False, fusion="none", rerank=False),
        RetrievalConfig(use_bm25=False, fusion="none", rerank=False),
        RetrievalConfig(rerank=False),
    ],
)
def test_named_ablations_run(db, embedder, ingested, cfg):
    with db.session() as c:
        r = retrieve(c, "termination for convenience", [ingested.id], cfg, embedder, None)
    assert r.chunks and r.trace.reranked == []
    assert (r.trace.bm25 == []) == (not cfg.use_bm25)
    assert (r.trace.dense == []) == (not cfg.use_dense)


def test_expansion_attaches_siblings(db, embedder, reranker, ingested):
    with db.session() as c:
        r = retrieve(
            c, "liability clause limits damages category 7", [ingested.id],
            RetrievalConfig(), embedder, reranker,
        )
    hit = next(x for x in r.chunks if x.chunk.clause_ref == "12.1")
    assert hit.sibling_ids and hit.context.count("12.1 Limitation of Liability.") == 1
    assert hit.chunk.text.split("\n\n", 1)[1][:40] in hit.context


@pytest.mark.parametrize(
    "kwargs",
    [
        {"doc_ids": []},
        {"config": RetrievalConfig(use_bm25=False, use_dense=False)},
        {"config": RetrievalConfig(fusion="none")},
        {"reranker": None},
    ],
)
def test_invalid_inputs_raise(db, embedder, reranker, ingested, kwargs):
    args = {
        "query": "fees", "doc_ids": [ingested.id], "config": RetrievalConfig(), "reranker": reranker,
    } | kwargs
    with db.session() as c, pytest.raises(ValueError):
        retrieve(c, args["query"], args["doc_ids"], args["config"], embedder, args["reranker"])


def test_empty_query_returns_empty(db, embedder, reranker, ingested):
    with db.session() as c:
        assert retrieve(c, "   ", [ingested.id], RetrievalConfig(), embedder, reranker).chunks == []
