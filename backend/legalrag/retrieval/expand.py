"""Sibling expansion: a matched piece of a split clause brings the rest of the clause."""

from __future__ import annotations

import sqlite3

from legalrag.documents import get_group
from legalrag.schemas import Chunk


def sibling_groups(conn: sqlite3.Connection, chunks: list[Chunk]) -> dict[int, list[Chunk]]:
    cache: dict[tuple[str, int], list[Chunk]] = {}
    out: dict[int, list[Chunk]] = {}
    for chunk in chunks:
        if chunk.parent_group is None:
            continue
        key = (chunk.doc_id, chunk.parent_group)
        if key not in cache:
            cache[key] = get_group(conn, *key)
        out[chunk.id] = cache[key]
    return out
