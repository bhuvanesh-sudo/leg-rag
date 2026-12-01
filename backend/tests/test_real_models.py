import pytest
from fastapi.testclient import TestClient

from legalrag.api.app import create_app
from legalrag.config import Settings
from tests.fakes import FakeLLM, scripted

pytestmark = pytest.mark.slow


def test_real_models_end_to_end(tmp_path, contract_pdf):
    from legalrag.retrieval.embedder import BgeEmbedder

    with TestClient(create_app(Settings(data_dir=tmp_path), llm=FakeLLM(scripted()))) as c:
        files = {"file": ("m.pdf", contract_pdf.read_bytes(), "application/pdf")}
        doc_id = c.post("/documents", files=files).json()["document"]["id"]
        query = "Can they end the contract without giving a reason?"
        r = c.post("/search", json={"query": query, "doc_ids": [doc_id]}).json()
    assert r["chunks"][0]["chunk"]["clause_ref"] == "11.2"
    assert len(BgeEmbedder("BAAI/bge-small-en-v1.5").embed_query("x")) == 384
