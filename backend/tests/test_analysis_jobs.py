import json
import re
import sqlite3
from types import SimpleNamespace

from legalrag.analysis.jobs import worry_job
from legalrag.analysis.prompts import ANALYSIS_PROMPT_VERSION
from legalrag.analysis.store import clear_for_document, get_state, mark_running
from legalrag.generation.llm import LLMError
from tests.fakes import FakeLLM


def _risk_reply(user):
    return json.dumps(
        {
            "results": [
                {
                    "id": int(cid),
                    "is_risk": True,
                    "clause_type": "T",
                    "severity": "LOW",
                    "explanation": "e",
                    "quote": "",
                }
                for cid in re.findall(r'<clause id="(\d+)"', user)
            ]
        }
    )


def _worry_reply():
    return json.dumps(
        {
            "summary": "s",
            "items": [{"priority": 1, "title": "t", "why": "w", "ask": "a", "finding_ids": [1]}],
        }
    )


def _state(db, settings, responder):
    return SimpleNamespace(db=db, llm=FakeLLM(responder), settings=settings)


def _start(db, key, doc_id):
    with db.session() as c:
        return mark_running(c, key, "worry", [doc_id], ANALYSIS_PROMPT_VERSION)


def test_worry_job_does_not_hold_write_lock_during_llm_call(db, settings, ingested):
    seen = []

    def responder(messages, model):
        if '"finding_ids"' in messages[0]["content"]:
            other = sqlite3.connect(db.path, timeout=0.2)
            try:
                other.execute("CREATE TABLE IF NOT EXISTS probe(x)")
                other.commit()
                seen.append("ok")
            except sqlite3.OperationalError as exc:
                seen.append(str(exc))
            finally:
                other.close()
            return _worry_reply()
        return _risk_reply(messages[-1]["content"])

    key = ingested.sha256
    worry_job(_state(db, settings, responder), ingested.id, key, _start(db, key, ingested.id))
    assert seen == ["ok"]


def test_reindex_during_worry_scan_does_not_resurrect_findings(db, settings, ingested):
    def responder(messages, model):
        if '"finding_ids"' not in messages[0]["content"]:
            with db.session() as c:
                clear_for_document(c, ingested.id)
            return _risk_reply(messages[-1]["content"])
        return _worry_reply()

    key = ingested.sha256
    worry_job(_state(db, settings, responder), ingested.id, key, _start(db, key, ingested.id))
    with db.session() as c:
        assert get_state(c, key, "risk") is None
        assert get_state(c, key, "worry") is None


def test_worry_failure_keeps_fresh_risk_scan(db, settings, ingested):
    def responder(messages, model):
        if '"finding_ids"' in messages[0]["content"]:
            raise LLMError("rate_limited", "Slow down.")
        return _risk_reply(messages[-1]["content"])

    key = ingested.sha256
    worry_job(_state(db, settings, responder), ingested.id, key, _start(db, key, ingested.id))
    with db.session() as c:
        assert get_state(c, key, "worry").status == "failed"
        assert get_state(c, key, "risk").status == "ready"
