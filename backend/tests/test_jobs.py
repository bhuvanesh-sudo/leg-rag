import pytest

from legalrag.config import Settings
from legalrag.documents import delete_document, get_document, set_status
from legalrag.ingest.jobs import (
    UploadRejected,
    create_document,
    ingest_document,
    recover_interrupted,
)


def test_ingest_contract_end_to_end(db, settings, embedder, contract_pdf):
    doc, created = create_document(db, settings, "msa.pdf", contract_pdf.read_bytes())
    assert created and doc.status == "queued"
    assert (settings.uploads_dir / f"{doc.id}.pdf").exists()
    done = ingest_document(db, settings, embedder, doc.id)
    assert done.status == "ready" and done.num_pages == 3 and done.error is None
    with db.session() as c:
        n = c.execute("select count(*) from chunks where doc_id=?", [doc.id]).fetchone()[0]
        v = c.execute("select count(*) from chunk_vecs where doc_id=?", [doc.id]).fetchone()[0]
        assert n == v
        q = "select count(*) from chunks_fts where chunks_fts match 'convenience'"
        assert c.execute(q).fetchone()[0] == 1


def test_duplicate_upload_returns_existing(db, settings, contract_pdf):
    a, _ = create_document(db, settings, "a.pdf", contract_pdf.read_bytes())
    b, created = create_document(db, settings, "b.pdf", contract_pdf.read_bytes())
    assert not created and b.id == a.id and len(list(settings.uploads_dir.iterdir())) == 1


@pytest.mark.parametrize(
    "data,status,msg",
    [
        (b"", 400, "Only PDF files are supported."),
        (b"hello world", 400, "Only PDF files are supported."),
        (b"%PDF-" + b"0" * (2 * 1024 * 1024), 413, "File exceeds the 1 MB upload limit."),
    ],
)
def test_upload_validation(db, tmp_path, data, status, msg):
    s = Settings(data_dir=tmp_path, max_upload_mb=1)
    with pytest.raises(UploadRejected) as e:
        create_document(db, s, "x.pdf", data)
    assert (e.value.status_code, e.value.message) == (status, msg)
    with db.session() as c:
        assert c.execute("select count(*) from documents").fetchone()[0] == 0


def test_encrypted_pdf_marks_failed(db, settings, embedder, encrypted_pdf):
    doc, _ = create_document(db, settings, "e.pdf", encrypted_pdf.read_bytes())
    done = ingest_document(db, settings, embedder, doc.id)
    assert done.status == "failed" and done.error == "This PDF is password-protected."


def test_reindex_replaces_chunks(db, settings, embedder, contract_pdf):
    doc, _ = create_document(db, settings, "m.pdf", contract_pdf.read_bytes())
    ingest_document(db, settings, embedder, doc.id)
    ingest_document(db, settings, embedder, doc.id)
    with db.session() as c:
        n = c.execute("select count(*) from chunks where doc_id=?", [doc.id]).fetchone()[0]
        v = c.execute("select count(*) from chunk_vecs where doc_id=?", [doc.id]).fetchone()[0]
        assert v == n
        q = "select count(*) from chunks_fts where chunks_fts match 'convenience'"
        assert c.execute(q).fetchone()[0] == 1


def test_delete_removes_all_rows(db, settings, embedder, contract_pdf):
    doc, _ = create_document(db, settings, "m.pdf", contract_pdf.read_bytes())
    ingest_document(db, settings, embedder, doc.id)
    with db.session() as c:
        delete_document(c, doc.id)
    with db.session() as c:
        for t in ("documents", "chunks", "chunk_vecs"):
            assert c.execute(f"select count(*) from {t}").fetchone()[0] == 0
        q = "select count(*) from chunks_fts where chunks_fts match 'convenience'"
        assert c.execute(q).fetchone()[0] == 0


def test_recover_interrupted_jobs(db, settings, contract_pdf):
    doc, _ = create_document(db, settings, "m.pdf", contract_pdf.read_bytes())
    with db.session() as c:
        set_status(c, doc.id, "indexing")
    assert recover_interrupted(db) == 1
    with db.session() as c:
        d = get_document(c, doc.id)
    assert d.status == "failed" and d.error == "Interrupted by a server restart. Re-index to retry."


def test_headings_only_pdf_fails_with_message(db, settings, embedder, tmp_path):
    from tests.conftest import make_pdf

    pdf = make_pdf(tmp_path / "h.pdf", [[("ARTICLE 1 DEFINITIONS", 13)]])
    doc, _ = create_document(db, settings, "h.pdf", pdf.read_bytes())
    done = ingest_document(db, settings, embedder, doc.id)
    assert done.status == "failed" and done.error == "No indexable text found in this PDF."


def test_ingest_of_vanished_document_returns_none(db, settings, embedder, contract_pdf):
    doc, _ = create_document(db, settings, "m.pdf", contract_pdf.read_bytes())
    with db.session() as c:
        delete_document(c, doc.id)
    assert ingest_document(db, settings, embedder, doc.id) is None


def test_chunk_ids_are_not_reused_after_delete(db, settings, embedder, contract_pdf, plain_letter_pdf):
    a, _ = create_document(db, settings, "a.pdf", contract_pdf.read_bytes())
    ingest_document(db, settings, embedder, a.id)
    with db.session() as c:
        old_max = c.execute("select max(id) from chunks").fetchone()[0]
        delete_document(c, a.id)
    b, _ = create_document(db, settings, "b.pdf", plain_letter_pdf.read_bytes())
    ingest_document(db, settings, embedder, b.id)
    with db.session() as c:
        assert c.execute("select min(id) from chunks").fetchone()[0] > old_max
