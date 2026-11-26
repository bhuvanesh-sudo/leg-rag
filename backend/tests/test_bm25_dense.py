import pytest

from legalrag.documents import get_chunks
from legalrag.ingest.jobs import create_document, ingest_document
from legalrag.retrieval.bm25 import bm25_search, sanitize_fts_query
from legalrag.retrieval.dense import dense_search


def test_sanitize_strips_syntax():
    assert (
        sanitize_fts_query('what\'s §11.2 "termination" NEAR*')
        == '"what" OR "s" OR "11" OR "2" OR "termination"'
    )
    assert sanitize_fts_query('"*" ()') == ""


@pytest.mark.parametrize("q", ['"', "*", "AND", "NEAR(", "§§§", "", "termination AND OR NOT"])
def test_bm25_survives_fts_syntax(db, ingested, q):
    with db.session() as c:
        hits = bm25_search(c, q, [ingested.id], 5)
    assert isinstance(hits, list)


def test_bm25_finds_exact_wording(db, ingested):
    with db.session() as c:
        hits = bm25_search(c, "termination for convenience", [ingested.id], 5)
        top = get_chunks(c, [hits[0].chunk_id])[hits[0].chunk_id]
    assert top.clause_ref == "11.2" and [h.rank for h in hits] == list(range(1, len(hits) + 1))


def test_bm25_and_dense_respect_doc_filter(db, settings, embedder, ingested, plain_letter_pdf):
    other, _ = create_document(db, settings, "l.pdf", plain_letter_pdf.read_bytes())
    ingest_document(db, settings, embedder, other.id)
    with db.session() as c:
        b = bm25_search(c, "termination", [other.id], 5)
        d = dense_search(c, embedder.embed_query("termination"), [other.id], 5)
        ids = {h.chunk_id for h in b + d}
        assert ids
        assert all(ch.doc_id == other.id for ch in get_chunks(c, list(ids)).values())


def test_dense_ranks_similar_text_first(db, embedder, ingested):
    with db.session() as c:
        qv = embedder.embed_query("Either party may terminate for any reason")
        hits = dense_search(c, qv, [ingested.id], 3)
        top = get_chunks(c, [hits[0].chunk_id])[hits[0].chunk_id]
    assert top.clause_ref == "11.2" and hits[0].score >= hits[-1].score
