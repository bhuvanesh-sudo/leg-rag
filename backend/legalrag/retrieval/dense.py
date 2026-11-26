"""Vector retrieval with sqlite-vec (cosine distance, partitioned by document)."""

from __future__ import annotations

import sqlite3

import numpy as np
import sqlite_vec

from legalrag.schemas import StageHit


def dense_search(
    conn: sqlite3.Connection, query_vec: np.ndarray, doc_ids: list[str], k: int
) -> list[StageHit]:
    blob = sqlite_vec.serialize_float32(np.asarray(query_vec, dtype=np.float32).tolist())
    found: list[tuple[float, int]] = []
    for doc_id in doc_ids:
        rows = conn.execute(
            "SELECT chunk_id, distance FROM chunk_vecs "
            "WHERE embedding MATCH ? AND k = ? AND doc_id = ? ORDER BY distance",
            [blob, k, doc_id],
        ).fetchall()
        found.extend((float(r["distance"]), int(r["chunk_id"])) for r in rows)
    found.sort()
    return [
        StageHit(chunk_id=cid, rank=i, score=1.0 - dist)
        for i, (dist, cid) in enumerate(found[:k], start=1)
    ]
