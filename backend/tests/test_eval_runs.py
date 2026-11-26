from legalrag.eval_runs import get_eval_run, insert_eval_run, list_eval_runs


def test_insert_list_get(db):
    with db.session() as c:
        a = insert_eval_run(
            c, kind="retrieval", dataset="cuad-test-50", config={"bm25": {}},
            metrics={"bm25": {"overall": {"mrr": 0.5}}}, git_sha="abc1234",
        )
        b = insert_eval_run(
            c, kind="retrieval", dataset="cuad-test-50", config={}, metrics={}, git_sha=None
        )
        assert [r.id for r in list_eval_runs(c)] == [b.id, a.id]
        got = get_eval_run(c, a.id)
    assert got.metrics["bm25"]["overall"]["mrr"] == 0.5 and got.git_sha == "abc1234"
    assert got.prompt_version is None


def test_eval_api(client):
    with client.app.state.db.session() as c:
        run = insert_eval_run(
            c, kind="retrieval", dataset="d", config={}, metrics={"x": 1}, git_sha=None
        )
    assert client.get("/eval/runs").json()["runs"][0]["id"] == run.id
    assert client.get(f"/eval/runs/{run.id}").json()["metrics"] == {"x": 1}
    r = client.get("/eval/runs/999")
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "not_found", "message": "Eval run not found."}
