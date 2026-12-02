"""Analysis results and job status, one row per (document key, kind)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from legalrag.db import Database
from legalrag.schemas import AnalysisState

INTERRUPTED = "Interrupted by a server restart. Run it again."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_state(conn: sqlite3.Connection, doc_key: str, kind: str) -> AnalysisState | None:
    row = conn.execute(
        "SELECT * FROM analysis_cache WHERE doc_key = ? AND kind = ?", [doc_key, kind]
    ).fetchone()
    if row is None:
        return None
    return AnalysisState(
        kind=row["kind"],
        status=row["status"],
        error=row["error"],
        result=json.loads(row["result_json"]) if row["result_json"] else None,
        prompt_version=row["prompt_version"],
        updated_at=row["updated_at"],
    )


def mark_running(
    conn: sqlite3.Connection, doc_key: str, kind: str, doc_ids: list[str], prompt_version: str
) -> str:
    """Start a run and return its id; only writes carrying this id can finish it."""
    run_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO analysis_cache(doc_key, kind, prompt_version, status, error, result_json,"
        " doc_ids_json, updated_at, run_id) VALUES (?,?,?,?,NULL,NULL,?,?,?)"
        " ON CONFLICT(doc_key, kind) DO UPDATE SET prompt_version = excluded.prompt_version,"
        " status = excluded.status, error = NULL, result_json = NULL,"
        " doc_ids_json = excluded.doc_ids_json, updated_at = excluded.updated_at,"
        " run_id = excluded.run_id",
        [doc_key, kind, prompt_version, "running", json.dumps(doc_ids), _now(), run_id],
    )
    return run_id


def is_current(conn: sqlite3.Connection, doc_key: str, kind: str, run_id: str) -> bool:
    """True while this run is the row's live run (not superseded, cleared or finished)."""
    row = conn.execute(
        "SELECT 1 FROM analysis_cache WHERE doc_key = ? AND kind = ? AND run_id = ?"
        " AND status = 'running'",
        [doc_key, kind, run_id],
    ).fetchone()
    return row is not None


def mark_ready(
    conn: sqlite3.Connection, doc_key: str, kind: str, result: dict, run_id: str
) -> bool:
    cur = conn.execute(
        "UPDATE analysis_cache SET status = 'ready', error = NULL, result_json = ?, updated_at = ?"
        " WHERE doc_key = ? AND kind = ? AND run_id = ? AND status = 'running'",
        [json.dumps(result), _now(), doc_key, kind, run_id],
    )
    return cur.rowcount == 1


def mark_failed(conn: sqlite3.Connection, doc_key: str, kind: str, error: str, run_id: str) -> bool:
    cur = conn.execute(
        "UPDATE analysis_cache SET status = 'failed', error = ?, result_json = NULL,"
        " updated_at = ? WHERE doc_key = ? AND kind = ? AND run_id = ? AND status = 'running'",
        [error, _now(), doc_key, kind, run_id],
    )
    return cur.rowcount == 1


def clear_for_document(conn: sqlite3.Connection, doc_id: str) -> int:
    rows = conn.execute("SELECT doc_key, kind, doc_ids_json FROM analysis_cache").fetchall()
    removed = 0
    for r in rows:
        if doc_id in json.loads(r["doc_ids_json"]):
            conn.execute(
                "DELETE FROM analysis_cache WHERE doc_key = ? AND kind = ?",
                [r["doc_key"], r["kind"]],
            )
            removed += 1
    return removed


def recover_interrupted_analyses(db: Database) -> int:
    with db.session() as conn:
        cur = conn.execute(
            "UPDATE analysis_cache SET status = 'failed', error = ?, updated_at = ?"
            " WHERE status = 'running'",
            [INTERRUPTED, _now()],
        )
        return cur.rowcount
