import json
import re

import pytest
from fastapi.testclient import TestClient

from legalrag.api.app import create_app
from legalrag.config import Settings
from legalrag.generation.llm import LLMError
from tests.fakes import FakeLLM, HashEmbedder, OverlapReranker


def risk_responder(messages, model):
    system, user = messages[0]["content"], messages[-1]["content"]
    if '"aspects"' in system:
        return json.dumps({"aspects": []})
    if '"finding_ids"' in system:
        return json.dumps(
            {
                "summary": "One thing.",
                "items": [
                    {"priority": 1, "title": "Exit", "why": "w", "ask": "a", "finding_ids": [1]}
                ],
            }
        )
    results = [
        {
            "id": int(cid),
            "is_risk": "terminate this Agreement" in text,
            "clause_type": "Termination",
            "severity": "MEDIUM",
            "explanation": "e",
            "quote": "",
        }
        for cid, text in re.findall(r'<clause id="(\d+)"[^>]*>\n(.*?)\n</clause>', user, re.S)
    ]
    return json.dumps({"results": results})


@pytest.fixture
def client(tmp_path):
    app = create_app(
        Settings(data_dir=tmp_path), HashEmbedder(), OverlapReranker(), FakeLLM(risk_responder)
    )
    with TestClient(app) as c:
        yield c


def upload(client, pdf, name="m.pdf"):
    r = client.post("/documents", files={"file": (name, pdf.read_bytes(), "application/pdf")})
    return r.json()["document"]["id"]


def test_risk_post_then_cached(client, contract_pdf):
    doc = upload(client, contract_pdf)
    r = client.post(f"/documents/{doc}/risk")
    assert r.status_code == 202 and r.json()["status"] == "running"
    got = client.get(f"/documents/{doc}/risk").json()
    assert got["status"] == "ready" and got["result"]["findings"]
    calls = len(client.app.state.llm.calls)
    assert client.post(f"/documents/{doc}/risk").status_code == 200
    assert len(client.app.state.llm.calls) == calls
    assert client.post(f"/documents/{doc}/risk", json={"rerun": True}).status_code == 202


def test_worry_reuses_risk(client, contract_pdf):
    doc = upload(client, contract_pdf)
    client.post(f"/documents/{doc}/worry")
    assert client.get(f"/documents/{doc}/worry").json()["result"]["items"]
    assert client.get(f"/documents/{doc}/risk").json()["status"] == "ready"


def test_worry_after_risk_does_not_rescan(client, contract_pdf):
    doc = upload(client, contract_pdf)
    client.post(f"/documents/{doc}/risk")
    calls = len(client.app.state.llm.calls)
    client.post(f"/documents/{doc}/worry")
    assert len(client.app.state.llm.calls) == calls + 1


def test_not_run_404(client, contract_pdf):
    doc = upload(client, contract_pdf)
    r = client.get(f"/documents/{doc}/risk")
    assert r.status_code == 404
    assert r.json()["detail"] == {
        "code": "not_run",
        "message": "This analysis has not been run yet.",
    }


def test_compare_same_document_rejected(client, contract_pdf):
    doc = upload(client, contract_pdf)
    r = client.post("/compare", json={"doc_a": doc, "doc_b": doc})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "same_document"


def test_compare_roundtrip(client, contract_pdf, plain_letter_pdf):
    a, b = upload(client, contract_pdf), upload(client, plain_letter_pdf, "l.pdf")
    assert client.post("/compare", json={"doc_a": a, "doc_b": b}).status_code == 202
    got = client.get("/compare", params={"doc_a": a, "doc_b": b}).json()
    assert got["status"] == "ready"
    assert [x["aspect"] for x in got["result"]["aspects"]][0] == "termination"


def test_failed_job_reports_error_and_rerun_works(tmp_path, contract_pdf):
    llm = FakeLLM(
        risk_responder,
        fail_with=LLMError(
            "rate_limited",
            "The LLM provider is rate limiting requests. Wait a minute and try again.",
        ),
    )
    app = create_app(Settings(data_dir=tmp_path), HashEmbedder(), OverlapReranker(), llm)
    with TestClient(app) as c:
        doc = upload(c, contract_pdf)
        c.post(f"/documents/{doc}/risk")
        got = c.get(f"/documents/{doc}/risk").json()
        assert got["status"] == "failed" and got["error"].startswith(
            "The LLM provider is rate limiting"
        )
        llm.fail_with = None
        assert c.post(f"/documents/{doc}/risk").status_code == 202
        assert c.get(f"/documents/{doc}/risk").json()["status"] == "ready"


def test_reindex_clears_analysis_cache(client, contract_pdf):
    doc = upload(client, contract_pdf)
    client.post(f"/documents/{doc}/risk")
    client.post(f"/documents/{doc}/reindex")
    assert client.get(f"/documents/{doc}/risk").status_code == 404


def test_analysis_requires_ready_document(client):
    assert client.post("/documents/nope/risk").status_code == 404
