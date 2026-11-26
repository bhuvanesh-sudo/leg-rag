from legalrag.documents import insert_document


def _upload(client, path, name="m.pdf"):
    r = client.post("/documents", files={"file": (name, path.read_bytes(), "application/pdf")})
    return r.json()["document"]["id"]


def test_search_returns_clause_and_trace(client, contract_pdf):
    doc_id = _upload(client, contract_pdf)
    r = client.post("/search", json={"query": "terminate for convenience", "doc_ids": [doc_id]})
    assert r.status_code == 200
    body = r.json()
    assert body["chunks"][0]["chunk"]["clause_ref"] == "11.2" and body["trace"]["reranked"]


def test_search_with_custom_config(client, contract_pdf):
    doc_id = _upload(client, contract_pdf)
    cfg = {"use_dense": False, "fusion": "none", "rerank": False}
    r = client.post("/search", json={"query": "fees", "doc_ids": [doc_id], "config": cfg})
    assert r.status_code == 200 and r.json()["trace"]["dense"] == []


def test_search_errors(client, encrypted_pdf):
    assert client.post("/search", json={"query": "x", "doc_ids": ["nope"]}).status_code == 404
    bad = _upload(client, encrypted_pdf, "e.pdf")
    r = client.post("/search", json={"query": "x", "doc_ids": [bad]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "document_failed"
    assert client.post("/search", json={"query": "  ", "doc_ids": [bad]}).status_code == 422
    assert client.post("/search", json={"query": "x", "doc_ids": []}).status_code == 422


def test_search_processing_document_409(client):
    with client.app.state.db.session() as c:
        insert_document(c, id="q1", filename="q.pdf", sha256="abc")
    r = client.post("/search", json={"query": "x", "doc_ids": ["q1"]})
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "processing", "message": "Document is still processing."}
