"""End-to-end check against the real LLM provider and real models (needs a key)."""

import json
import os

import pytest
from fastapi.testclient import TestClient

from legalrag.api.app import create_app
from legalrag.config import ENV_FILE, Settings


def _settings(**overrides):
    """A Settings that reads backend/.env (like the running app) if it exists."""
    kwargs = {"_env_file": ENV_FILE} if ENV_FILE.exists() else {}
    return Settings(**kwargs, **overrides)


pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not (os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY") or _settings().llm_api_key),
        reason="set LLM_API_KEY or GROQ_API_KEY, or put one in backend/.env, to run against"
        " the real provider",
    ),
]


def test_real_provider_answers_with_citations(tmp_path, contract_pdf):
    with TestClient(create_app(_settings(data_dir=tmp_path))) as c:
        files = {"file": ("m.pdf", contract_pdf.read_bytes(), "application/pdf")}
        doc = c.post("/documents", files=files).json()["document"]
        chat = c.post("/chats", json={"doc_ids": [doc["id"]]}).json()
        question = (
            "Can either party end the agreement without a reason, and how much notice is needed?"
        )
        r = c.post(f"/chats/{chat['id']}/messages", json={"question": question})
    events = []
    for block in r.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    names = [e for e, _ in events]
    assert names[-1] == "done", events[-1]
    answer = events[-1][1]["result"]["answer"]
    assert "[1]" in answer or "[2]" in answer
    assert events[-1][1]["result"]["verification"]["total"] >= 1
