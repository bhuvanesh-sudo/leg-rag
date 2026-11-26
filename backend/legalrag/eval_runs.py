"""Persistence for evaluation runs."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from legalrag.schemas import EvalRun


def _run(row: sqlite3.Row) -> EvalRun:
    return EvalRun(
        id=row["id"],
        kind=row["kind"],
        dataset=row["dataset"],
        config=json.loads(row["config_json"]),
        prompt_version=row["prompt_version"],
        git_sha=row["git_sha"],
        metrics=json.loads(row["metrics_json"]),
        created_at=row["created_at"],
    )


def insert_eval_run(
    conn: sqlite3.Connection,
    *,
    kind: str,
    dataset: str,
    config: dict,
    metrics: dict,
    git_sha: str | None,
    prompt_version: str | None = None,
) -> EvalRun:
    cur = conn.execute(
        "INSERT INTO eval_runs(kind, dataset, config_json, prompt_version, git_sha, metrics_json,"
        " created_at) VALUES (?,?,?,?,?,?,?)",
        [
            kind,
            dataset,
            json.dumps(config),
            prompt_version,
            git_sha,
            json.dumps(metrics),
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ],
    )
    run = get_eval_run(conn, int(cur.lastrowid))
    assert run is not None
    return run


def list_eval_runs(conn: sqlite3.Connection) -> list[EvalRun]:
    return [_run(r) for r in conn.execute("SELECT * FROM eval_runs ORDER BY id DESC")]


def get_eval_run(conn: sqlite3.Connection, run_id: int) -> EvalRun | None:
    row = conn.execute("SELECT * FROM eval_runs WHERE id = ?", [run_id]).fetchone()
    return _run(row) if row else None
