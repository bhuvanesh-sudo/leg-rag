from legalrag.analysis.store import (
    clear_for_document,
    get_state,
    mark_failed,
    mark_ready,
    mark_running,
    recover_interrupted_analyses,
)
from legalrag.documents import list_chunks


def test_lifecycle(db):
    with db.session() as c:
        assert get_state(c, "k", "risk") is None
        run = mark_running(c, "k", "risk", ["d1"], "v1")
        assert get_state(c, "k", "risk").status == "running"
        mark_ready(c, "k", "risk", {"findings": []}, run)
        s = get_state(c, "k", "risk")
    assert s.status == "ready" and s.result == {"findings": []} and s.prompt_version == "v1"


def test_failed_then_rerun_clears_error(db):
    with db.session() as c:
        run = mark_running(c, "k", "worry", ["d1"], "v1")
        mark_failed(c, "k", "worry", "boom", run)
        assert get_state(c, "k", "worry").error == "boom"
        mark_running(c, "k", "worry", ["d1"], "v1")
        s = get_state(c, "k", "worry")
    assert s.status == "running" and s.error is None and s.result is None


def test_clear_for_document(db):
    with db.session() as c:
        mark_running(c, "a", "risk", ["d1"], "v")
        mark_running(c, "a:b", "compare", ["d1", "d2"], "v")
        mark_running(c, "b", "risk", ["d2"], "v")
        assert clear_for_document(c, "d1") == 2
        assert get_state(c, "b", "risk") is not None


def test_recover_interrupted_analyses(db):
    with db.session() as c:
        mark_running(c, "k", "risk", ["d1"], "v")
    assert recover_interrupted_analyses(db) == 1
    with db.session() as c:
        s = get_state(c, "k", "risk")
    assert s.status == "failed" and s.error == "Interrupted by a server restart. Run it again."


def test_list_chunks_in_order(db, ingested):
    with db.session() as c:
        chunks = list_chunks(c, ingested.id)
    assert [x.ord for x in chunks] == sorted(x.ord for x in chunks) and len(chunks) > 3


def test_writes_from_a_superseded_run_are_ignored(db):
    with db.session() as c:
        old = mark_running(c, "k", "risk", ["d1"], "v")
        new = mark_running(c, "k", "risk", ["d1"], "v")
        assert old != new
        assert mark_ready(c, "k", "risk", {"findings": ["stale"]}, old) is False
        assert mark_failed(c, "k", "risk", "stale", old) is False
        assert get_state(c, "k", "risk").status == "running"
        assert mark_ready(c, "k", "risk", {"findings": []}, new) is True
        assert get_state(c, "k", "risk").result == {"findings": []}


def test_writes_after_clear_do_not_resurrect_row(db):
    with db.session() as c:
        run = mark_running(c, "k", "risk", ["d1"], "v")
        clear_for_document(c, "d1")
        assert mark_ready(c, "k", "risk", {"findings": []}, run) is False
        assert get_state(c, "k", "risk") is None
