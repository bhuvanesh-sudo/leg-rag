import pytest

from legalrag.documents import get_chunks
from legalrag.retrieval.expand import sibling_groups
from legalrag.retrieval.fusion import rrf
from legalrag.retrieval.rerank import rerank
from legalrag.schemas import StageHit


def H(*ids):
    return [StageHit(chunk_id=i, rank=r, score=0.0) for r, i in enumerate(ids, start=1)]


def test_rrf_scores_and_order():
    fused = rrf([H(1, 2, 3), H(3, 1, 4)], k=60)
    assert [h.chunk_id for h in fused] == [1, 3, 2, 4]
    assert fused[0].score == pytest.approx(1 / 61 + 1 / 62)
    assert [h.rank for h in fused] == [1, 2, 3, 4]


def test_rrf_single_list_preserves_order():
    assert [h.chunk_id for h in rrf([H(7, 5, 9)])] == [7, 5, 9]


def test_rerank_orders_by_score(db, ingested, reranker):
    with db.session() as c:
        chunks = list(get_chunks(c, [r[0] for r in c.execute("select id from chunks")]).values())
    top = rerank("prepaid fees refund termination", chunks, reranker, k=2)
    assert top[0][0].clause_ref == "11.3" and len(top) == 2 and top[0][1] >= top[1][1]


def test_sibling_groups(db, ingested):
    with db.session() as c:
        ids = [r[0] for r in c.execute("select id from chunks order by ord")]
        chunks = get_chunks(c, ids)
        part = next(ch for ch in chunks.values() if ch.clause_ref == "12.1")
        lone = next(ch for ch in chunks.values() if ch.clause_ref == "11.2")
        groups = sibling_groups(c, [part, lone])
    assert lone.id not in groups
    sibs = groups[part.id]
    assert len(sibs) >= 3 and part.id in [s.id for s in sibs]
    assert [s.ord for s in sibs] == sorted(s.ord for s in sibs)
