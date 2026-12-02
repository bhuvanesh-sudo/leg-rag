"""Risk scan, worry list and comparison against the real LLM provider (needs a key)."""

import os

import pytest
from fastapi.testclient import TestClient

from legalrag.api.app import create_app
from legalrag.config import Settings

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not (os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY")),
        reason="set LLM_API_KEY or GROQ_API_KEY to run against the real provider",
    ),
]


def _upload(c, pdf, name):
    files = {"file": (name, pdf.read_bytes(), "application/pdf")}
    return c.post("/documents", files=files).json()["document"]["id"]


def test_real_risk_worry_and_compare(tmp_path, contract_pdf, plain_letter_pdf):
    with TestClient(create_app(Settings(data_dir=tmp_path))) as c:
        a = _upload(c, contract_pdf, "m.pdf")
        b = _upload(c, plain_letter_pdf, "l.pdf")

        c.post(f"/documents/{a}/worry")
        risk = c.get(f"/documents/{a}/risk").json()
        assert risk["status"] == "ready", risk
        findings = risk["result"]["findings"]
        assert findings and all(f["severity"] in {"HIGH", "MEDIUM", "LOW"} for f in findings)
        worry = c.get(f"/documents/{a}/worry").json()
        assert worry["status"] == "ready", worry
        ids = {f["id"] for f in findings}
        assert all(set(i["finding_ids"]) <= ids for i in worry["result"]["items"])

        c.post("/compare", json={"doc_a": a, "doc_b": b})
        cmp = c.get("/compare", params={"doc_a": a, "doc_b": b}).json()
        assert cmp["status"] == "ready", cmp
        assert len(cmp["result"]["aspects"]) == 5
