"""Document and chunk persistence. All SQL for these tables lives here."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import numpy as np
import sqlite_vec

from legalrag.schemas import Chunk, ChunkDraft, Document, DocumentStatus, PageBoxes


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _doc(row: sqlite3.Row) -> Document:
    return Document(
        id=row["id"],
        filename=row["filename"],
        sha256=row["sha256"],
        num_pages=row["num_pages"],
        status=row["status"],
        error=row["error"],
        warnings=json.loads(row["warnings_json"]),
        created_at=row["created_at"],
    )


def _chunk(row: sqlite3.Row) -> Chunk:
    return Chunk(
        id=row["id"],
        doc_id=row["doc_id"],
        ord=row["ord"],
        text=row["text"],
        section_path=row["section_path"],
        clause_ref=row["clause_ref"],
        page_start=row["page_start"],
        page_end=row["page_end"],
        bboxes=[PageBoxes(**b) for b in json.loads(row["bboxes_json"])],
        parent_group=row["parent_group"],
    )


def insert_document(conn: sqlite3.Connection, *, id: str, filename: str, sha256: str) -> Document:
    conn.execute(
        "INSERT INTO documents(id, filename, sha256, status, created_at) VALUES (?,?,?,?,?)",
        [id, filename, sha256, "queued", _now()],
    )
    doc = get_document(conn, id)
    assert doc is not None
    return doc


def get_document(conn: sqlite3.Connection, doc_id: str) -> Document | None:
    row = conn.execute("SELECT * FROM documents WHERE id = ?", [doc_id]).fetchone()
    return _doc(row) if row else None


def get_document_by_sha(conn: sqlite3.Connection, sha256: str) -> Document | None:
    row = conn.execute("SELECT * FROM documents WHERE sha256 = ?", [sha256]).fetchone()
    return _doc(row) if row else None


def list_documents(conn: sqlite3.Connection) -> list[Document]:
    rows = conn.execute("SELECT * FROM documents ORDER BY created_at DESC, rowid DESC")
    return [_doc(r) for r in rows]


def set_status(
    conn: sqlite3.Connection,
    doc_id: str,
    status: DocumentStatus,
    *,
    error: str | None = None,
    num_pages: int | None = None,
    warnings: list[str] | None = None,
) -> None:
    sets, params = ["status = ?", "error = ?"], [status, error]
    if num_pages is not None:
        sets.append("num_pages = ?")
        params.append(num_pages)
    if warnings is not None:
        sets.append("warnings_json = ?")
        params.append(json.dumps(warnings))
    conn.execute(f"UPDATE documents SET {', '.join(sets)} WHERE id = ?", [*params, doc_id])


def _delete_chunks(conn: sqlite3.Connection, doc_id: str) -> None:
    rows = conn.execute(
        "SELECT id, text, section_path FROM chunks WHERE doc_id = ?", [doc_id]
    ).fetchall()
    for r in rows:
        conn.execute(
            "INSERT INTO chunks_fts(chunks_fts, rowid, text, section_path) VALUES('delete', ?, ?, ?)",
            [r["id"], r["text"], r["section_path"]],
        )
        conn.execute("DELETE FROM chunk_vecs WHERE chunk_id = ?", [r["id"]])
    conn.execute("DELETE FROM chunks WHERE doc_id = ?", [doc_id])


def replace_chunks(
    conn: sqlite3.Connection, doc_id: str, drafts: list[ChunkDraft], embeddings: np.ndarray
) -> list[int]:
    if len(drafts) != len(embeddings):
        raise ValueError("drafts and embeddings differ in length")
    _delete_chunks(conn, doc_id)
    ids: list[int] = []
    for draft, vec in zip(drafts, embeddings, strict=True):
        cur = conn.execute(
            "INSERT INTO chunks(doc_id, ord, text, section_path, clause_ref, page_start, page_end,"
            " bboxes_json, parent_group) VALUES (?,?,?,?,?,?,?,?,?)",
            [
                doc_id,
                draft.ord,
                draft.text,
                draft.section_path,
                draft.clause_ref,
                draft.page_start,
                draft.page_end,
                json.dumps([b.model_dump() for b in draft.bboxes]),
                draft.parent_group,
            ],
        )
        cid = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO chunks_fts(rowid, text, section_path) VALUES (?,?,?)",
            [cid, draft.text, draft.section_path],
        )
        conn.execute(
            "INSERT INTO chunk_vecs(chunk_id, doc_id, embedding) VALUES (?,?,?)",
            [cid, doc_id, sqlite_vec.serialize_float32(np.asarray(vec, dtype=np.float32).tolist())],
        )
        ids.append(cid)
    return ids


def delete_document(conn: sqlite3.Connection, doc_id: str) -> None:
    _delete_chunks(conn, doc_id)
    conn.execute("DELETE FROM documents WHERE id = ?", [doc_id])


def get_chunks(conn: sqlite3.Connection, ids: list[int]) -> dict[int, Chunk]:
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    rows = conn.execute(f"SELECT * FROM chunks WHERE id IN ({marks})", list(ids))
    return {r["id"]: _chunk(r) for r in rows}


def get_group(conn: sqlite3.Connection, doc_id: str, parent_group: int) -> list[Chunk]:
    rows = conn.execute(
        "SELECT * FROM chunks WHERE doc_id = ? AND parent_group = ? ORDER BY ord",
        [doc_id, parent_group],
    )
    return [_chunk(r) for r in rows]


def list_chunks(conn: sqlite3.Connection, doc_id: str) -> list[Chunk]:
    rows = conn.execute("SELECT * FROM chunks WHERE doc_id = ? ORDER BY ord", [doc_id])
    return [_chunk(r) for r in rows]
