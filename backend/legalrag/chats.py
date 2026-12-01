"""Chat and message persistence."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from legalrag.schemas import Chat, ChatDetail, Message, Source, Verification

DEFAULT_TITLE = "New chat"
TITLE_MAX = 60


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _chat(row: sqlite3.Row) -> Chat:
    return Chat(
        id=row["id"],
        title=row["title"],
        doc_ids=json.loads(row["doc_ids_json"]),
        created_at=row["created_at"],
    )


def _message(row: sqlite3.Row) -> Message:
    verification = row["verification_json"]
    return Message(
        id=row["id"],
        chat_id=row["chat_id"],
        role=row["role"],
        content=row["content"],
        rewritten_query=row["rewritten_query"],
        sources=[Source(**s) for s in json.loads(row["sources_json"])],
        verification=Verification(**json.loads(verification)) if verification else None,
        prompt_version=row["prompt_version"],
        created_at=row["created_at"],
    )


def _title(question: str) -> str:
    one_line = " ".join(question.split())
    if len(one_line) <= TITLE_MAX:
        return one_line
    return one_line[:TITLE_MAX].rstrip() + "…"


def create_chat(conn: sqlite3.Connection, doc_ids: list[str]) -> Chat:
    chat_id = uuid.uuid4().hex[:12]
    conn.execute(
        "INSERT INTO chats(id, title, doc_ids_json, created_at) VALUES (?,?,?,?)",
        [chat_id, DEFAULT_TITLE, json.dumps(doc_ids), _now()],
    )
    return _chat(conn.execute("SELECT * FROM chats WHERE id = ?", [chat_id]).fetchone())


def list_chats(conn: sqlite3.Connection) -> list[Chat]:
    rows = conn.execute("SELECT * FROM chats ORDER BY created_at DESC, rowid DESC")
    return [_chat(r) for r in rows]


def get_chat(conn: sqlite3.Connection, chat_id: str) -> ChatDetail | None:
    row = conn.execute("SELECT * FROM chats WHERE id = ?", [chat_id]).fetchone()
    if row is None:
        return None
    messages = [
        _message(m)
        for m in conn.execute("SELECT * FROM messages WHERE chat_id = ? ORDER BY id", [chat_id])
    ]
    return ChatDetail(**_chat(row).model_dump(), messages=messages)


def delete_chat(conn: sqlite3.Connection, chat_id: str) -> bool:
    return conn.execute("DELETE FROM chats WHERE id = ?", [chat_id]).rowcount > 0


def add_exchange(
    conn: sqlite3.Connection,
    chat_id: str,
    question: str,
    answer: str,
    *,
    rewritten_query: str | None,
    sources: list[Source],
    trace: dict | None,
    verification: Verification | None,
    prompt_version: str,
) -> tuple[Message, Message]:
    now = _now()
    insert = (
        "INSERT INTO messages(chat_id, role, content, rewritten_query, sources_json, trace_json,"
        " verification_json, prompt_version, created_at) VALUES (?,?,?,?,?,?,?,?,?)"
    )
    user_id = conn.execute(
        insert, [chat_id, "user", question, None, "[]", None, None, None, now]
    ).lastrowid
    assistant_id = conn.execute(
        insert,
        [
            chat_id,
            "assistant",
            answer,
            rewritten_query,
            json.dumps([s.model_dump() for s in sources]),
            json.dumps(trace) if trace is not None else None,
            verification.model_dump_json() if verification else None,
            prompt_version,
            now,
        ],
    ).lastrowid
    conn.execute(
        "UPDATE chats SET title = ? WHERE id = ? AND title = ?",
        [_title(question), chat_id, DEFAULT_TITLE],
    )
    rows = conn.execute(
        "SELECT * FROM messages WHERE id IN (?, ?) ORDER BY id", [user_id, assistant_id]
    ).fetchall()
    return _message(rows[0]), _message(rows[1])


def recent_turns(conn: sqlite3.Connection, chat_id: str, limit_turns: int = 6) -> list[dict]:
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        [chat_id, limit_turns],
    ).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]
