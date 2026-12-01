import json

import pytest
from fastapi.testclient import TestClient

from legalrag.api.app import create_app
from legalrag.api.routes_chat import relay
from legalrag.config import Settings
from legalrag.generation.llm import LLMError
from tests.fakes import FakeLLM, HashEmbedder, OverlapReranker, scripted


def sse(resp):
    out = []
    for block in resp.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def upload_and_chat(client, pdf):
    files = {"file": ("m.pdf", pdf.read_bytes(), "application/pdf")}
    doc = client.post("/documents", files=files).json()["document"]
    return client.post("/chats", json={"doc_ids": [doc["id"]]}).json()


def test_ask_streams_events_and_persists(client, contract_pdf):
    chat = upload_and_chat(client, contract_pdf)
    r = client.post(
        f"/chats/{chat['id']}/messages", json={"question": "can either party terminate for convenience"}
    )
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = sse(r)
    assert [e for e, _ in evs][-3:] == ["sources", "verification", "done"]
    assert "message_id" in evs[-1][1]
    detail = client.get(f"/chats/{chat['id']}").json()
    assert detail["title"].startswith("can either party") and len(detail["messages"]) == 2
    assert detail["messages"][1]["verification"]["supported"] == 1
    assert client.get("/chats").json()["chats"][0]["id"] == chat["id"]


def test_chat_errors(client, contract_pdf):
    assert client.post("/chats/nope/messages", json={"question": "x"}).status_code == 404
    assert client.post("/chats", json={"doc_ids": ["nope"]}).status_code == 404
    assert client.post("/chats", json={"doc_ids": []}).status_code == 422
    chat = upload_and_chat(client, contract_pdf)
    assert client.post(f"/chats/{chat['id']}/messages", json={"question": "   "}).status_code == 422
    assert client.delete(f"/chats/{chat['id']}").status_code == 204
    r = client.get(f"/chats/{chat['id']}")
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "not_found", "message": "Chat not found."}


def test_llm_error_streams_error_and_saves_nothing(tmp_path, contract_pdf):
    def respond(m, model):
        raise LLMError("rate_limited", "The LLM provider is rate limiting requests. Wait a minute and try again.")

    app = create_app(
        Settings(data_dir=tmp_path, abstain_threshold=0.0), HashEmbedder(), OverlapReranker(),
        FakeLLM(respond),
    )
    with TestClient(app) as c:
        chat = upload_and_chat(c, contract_pdf)
        evs = sse(c.post(f"/chats/{chat['id']}/messages", json={"question": "terminate for convenience"}))
        assert evs[-1][0] == "error"
        assert c.get(f"/chats/{chat['id']}").json()["messages"] == []


def test_closed_stream_persists_nothing(client, contract_pdf):
    chat = upload_and_chat(client, contract_pdf)
    state = client.app.state
    gen = relay(state, chat["id"], "terminate for convenience", chat["doc_ids"])
    first = next(gen)
    assert first.startswith("event: token")
    gen.close()
    assert client.get(f"/chats/{chat['id']}").json()["messages"] == []


def test_missing_key_fails_startup(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    app = create_app(Settings(data_dir=tmp_path), HashEmbedder(), OverlapReranker())
    with pytest.raises(RuntimeError, match="Set LLM_API_KEY"):
        with TestClient(app):
            pass


def test_local_provider_needs_no_key(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    s = Settings(data_dir=tmp_path, llm_base_url="http://localhost:11434/v1")
    with TestClient(create_app(s, HashEmbedder(), OverlapReranker())) as c:
        assert c.get("/chats").json() == {"chats": []}


def test_unexpected_failure_streams_internal_error(tmp_path, contract_pdf):
    class BrokenReranker:
        def score(self, query, texts):
            raise RuntimeError("reranker crashed")

    app = create_app(
        Settings(data_dir=tmp_path, abstain_threshold=0.0), HashEmbedder(), BrokenReranker(),
        FakeLLM(scripted()),
    )
    with TestClient(app) as c:
        chat = upload_and_chat(c, contract_pdf)
        evs = sse(c.post(f"/chats/{chat['id']}/messages", json={"question": "terminate for convenience"}))
        assert evs[-1] == ("error", {
            "code": "internal_error",
            "message": "Something went wrong while answering. Try again.",
        })
        assert c.get(f"/chats/{chat['id']}").json()["messages"] == []
