from unittest.mock import ANY

import pytest
from fastapi.testclient import TestClient

from legalrag.api.app import create_app
from legalrag.config import Settings
from legalrag.db import Database, migrate
from legalrag.documents import set_status
from legalrag.ingest.jobs import create_document
from tests.fakes import FakeLLM, HashEmbedder, OverlapReranker, scripted


def upload(client, path, name="msa.pdf"):
    return client.post("/documents", files={"file": (name, path.read_bytes(), "application/pdf")})


def test_upload_ingests_and_lists(client, contract_pdf):
    r = upload(client, contract_pdf)
    assert r.status_code == 202 and r.json()["duplicate"] is False
    doc_id = r.json()["document"]["id"]
    assert client.get(f"/documents/{doc_id}").json()["status"] == "ready"
    assert [d["id"] for d in client.get("/documents").json()["documents"]] == [doc_id]
    f = client.get(f"/documents/{doc_id}/file")
    assert f.status_code == 200 and f.headers["content-type"] == "application/pdf"


def test_duplicate_upload(client, contract_pdf):
    first = upload(client, contract_pdf).json()["document"]["id"]
    r = upload(client, contract_pdf, "copy.pdf")
    assert r.status_code == 200 and r.json() == {"document": ANY, "duplicate": True}
    assert r.json()["document"]["id"] == first


@pytest.mark.parametrize(
    "data,status,code", [(b"", 400, "invalid_upload"), (b"plain text", 400, "invalid_upload")]
)
def test_upload_rejects_bad_files(client, data, status, code):
    r = client.post("/documents", files={"file": ("x.pdf", data, "application/pdf")})
    assert r.status_code == status and r.json()["detail"]["code"] == code
    assert client.get("/documents").json()["documents"] == []


def test_upload_rejects_oversize(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, max_upload_mb=1), HashEmbedder(), OverlapReranker(), FakeLLM(scripted()))
    with TestClient(app) as c:
        data = b"%PDF-" + b"0" * (2 << 20)
        r = c.post("/documents", files={"file": ("x.pdf", data, "application/pdf")})
    assert r.status_code == 413
    assert r.json()["detail"] == {"code": "too_large", "message": "File exceeds the 1 MB upload limit."}


def test_encrypted_upload_reports_failure(client, encrypted_pdf):
    doc = upload(client, encrypted_pdf).json()["document"]
    got = client.get(f"/documents/{doc['id']}").json()
    assert got["status"] == "failed" and got["error"] == "This PDF is password-protected."


def test_delete_and_reindex(client, contract_pdf, tmp_path):
    doc_id = upload(client, contract_pdf).json()["document"]["id"]
    assert client.post(f"/documents/{doc_id}/reindex").status_code == 202
    assert client.get(f"/documents/{doc_id}").json()["status"] == "ready"
    assert client.delete(f"/documents/{doc_id}").status_code == 204
    assert client.get(f"/documents/{doc_id}").status_code == 404
    assert not (tmp_path / "uploads" / f"{doc_id}.pdf").exists()


def test_unknown_document_404(client):
    r = client.get("/documents/nope")
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "not_found", "message": "Document not found."}


def test_startup_recovers_interrupted(tmp_path, contract_pdf):
    s = Settings(data_dir=tmp_path)
    db = Database(s.db_path)
    s.uploads_dir.mkdir(parents=True)
    migrate(db)
    doc, _ = create_document(db, s, "m.pdf", contract_pdf.read_bytes())
    with db.session() as c:
        set_status(c, doc.id, "parsing")
    with TestClient(create_app(s, HashEmbedder(), OverlapReranker(), FakeLLM(scripted()))) as c:
        got = c.get(f"/documents/{doc.id}").json()
    assert got["error"] == "Interrupted by a server restart. Re-index to retry."


def test_delete_while_processing_is_409(client):
    from legalrag.documents import insert_document

    with client.app.state.db.session() as c:
        insert_document(c, id="q1", filename="q.pdf", sha256="abc")
    r = client.delete("/documents/q1")
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "processing", "message": "Document is still processing."}
