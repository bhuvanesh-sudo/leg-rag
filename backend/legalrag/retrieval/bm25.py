"""Keyword retrieval with SQLite FTS5 (BM25 ranking)."""

from __future__ import annotations

import re
import sqlite3

from legalrag.schemas import StageHit

_TOKEN = re.compile(r"[A-Za-z0-9]+")
_OPERATORS = {"AND", "OR", "NOT", "NEAR"}


def sanitize_fts_query(query: str) -> str:
    """Reduce free text to a safe FTS5 query: quoted word tokens joined with OR."""
    tokens = [t for t in _TOKEN.findall(query) if t.upper() not in _OPERATORS]
    return " OR ".join(f'"{t}"' for t in tokens)


def bm25_search(conn: sqlite3.Connection, query: str, doc_ids: list[str], k: int) -> list[StageHit]:
    match = sanitize_fts_query(query)
    if not match or not doc_ids:
        return []
    marks = ",".join("?" * len(doc_ids))
    rows = conn.execute(
        "SELECT chunks.id AS id, bm25(chunks_fts) AS score FROM chunks_fts "
        "JOIN chunks ON chunks.id = chunks_fts.rowid "
        f"WHERE chunks_fts MATCH ? AND chunks.doc_id IN ({marks}) "
        "ORDER BY score LIMIT ?",
        [match, *doc_ids, k],
    ).fetchall()
    return [
        StageHit(chunk_id=r["id"], rank=i, score=-float(r["score"]))
        for i, r in enumerate(rows, start=1)
    ]
