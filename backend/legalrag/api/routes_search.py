"""POST /search: run the retrieval pipeline directly (for inspection and debugging)."""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StringConstraints

from legalrag.api.app import api_error
from legalrag.documents import get_document
from legalrag.retrieval.pipeline import retrieve
from legalrag.schemas import Document, RetrievalConfig, RetrievalResult

router = APIRouter(tags=["search"])


class SearchRequest(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    doc_ids: list[str] = Field(min_length=1)
    config: RetrievalConfig = RetrievalConfig()


def require_ready(conn: sqlite3.Connection, doc_id: str) -> Document:
    doc = get_document(conn, doc_id)
    if doc is None:
        raise api_error(404, "not_found", "Document not found.")
    if doc.status == "failed":
        raise api_error(409, "document_failed", f"Document failed to ingest: {doc.error}")
    if doc.status != "ready":
        raise api_error(409, "processing", "Document is still processing.")
    return doc


@router.post("/search", response_model=RetrievalResult)
def search(request: Request, body: SearchRequest):
    s = request.app.state
    with s.db.session() as conn:
        for doc_id in body.doc_ids:
            require_ready(conn, doc_id)
        try:
            return retrieve(conn, body.query, body.doc_ids, body.config, s.embedder, s.reranker)
        except ValueError as exc:
            raise api_error(422, "invalid_config", str(exc)) from exc
