"""Document upload, listing, file download, deletion and re-indexing."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from legalrag.analysis.store import clear_for_document
from legalrag.api.app import api_error
from legalrag.documents import delete_document, get_document, list_documents, set_status
from legalrag.ingest.jobs import UploadRejected, create_document, ingest_document
from legalrag.schemas import Document

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

IN_PROGRESS = {"queued", "parsing", "indexing"}


class UploadResponse(BaseModel):
    document: Document
    duplicate: bool


class DocumentList(BaseModel):
    documents: list[Document]


def _get_or_404(request: Request, doc_id: str) -> Document:
    with request.app.state.db.session() as conn:
        doc = get_document(conn, doc_id)
    if doc is None:
        raise api_error(404, "not_found", "Document not found.")
    return doc


def _schedule(request: Request, tasks: BackgroundTasks, doc_id: str) -> None:
    s = request.app.state
    tasks.add_task(ingest_document, s.db, s.settings, s.embedder, doc_id)


@router.post("", response_model=UploadResponse, status_code=202)
async def upload_document(
    request: Request, tasks: BackgroundTasks, file: Annotated[UploadFile, File()]
):
    data = await file.read()
    try:
        doc, created = create_document(
            request.app.state.db, request.app.state.settings, file.filename or "document.pdf", data
        )
    except UploadRejected as exc:
        code = "too_large" if exc.status_code == 413 else "invalid_upload"
        raise api_error(exc.status_code, code, exc.message) from exc
    if not created:
        body = UploadResponse(document=doc, duplicate=True)
        return JSONResponse(status_code=200, content=body.model_dump())
    _schedule(request, tasks, doc.id)
    return UploadResponse(document=doc, duplicate=False)


@router.get("", response_model=DocumentList)
def get_documents(request: Request):
    with request.app.state.db.session() as conn:
        return DocumentList(documents=list_documents(conn))


@router.get("/{doc_id}", response_model=Document)
def get_one(request: Request, doc_id: str):
    return _get_or_404(request, doc_id)


@router.get("/{doc_id}/file")
def get_file(request: Request, doc_id: str):
    doc = _get_or_404(request, doc_id)
    path = request.app.state.settings.uploads_dir / f"{doc.id}.pdf"
    if not path.exists():
        raise api_error(404, "not_found", "Document not found.")
    return FileResponse(path, media_type="application/pdf", filename=doc.filename)


@router.delete("/{doc_id}", status_code=204)
def delete_one(request: Request, doc_id: str):
    doc = _get_or_404(request, doc_id)
    if doc.status in IN_PROGRESS:
        raise api_error(409, "processing", "Document is still processing.")
    with request.app.state.db.session() as conn:
        clear_for_document(conn, doc_id)
        delete_document(conn, doc_id)
    path = request.app.state.settings.uploads_dir / f"{doc_id}.pdf"
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove %s; delete it manually", path, exc_info=True)
    return Response(status_code=204)


@router.post("/{doc_id}/reindex", response_model=Document, status_code=202)
def reindex(request: Request, tasks: BackgroundTasks, doc_id: str):
    doc = _get_or_404(request, doc_id)
    if doc.status in IN_PROGRESS:
        raise api_error(409, "processing", "Document is still processing.")
    with request.app.state.db.session() as conn:
        clear_for_document(conn, doc_id)
        set_status(conn, doc_id, "queued")
        doc = get_document(conn, doc_id)
    _schedule(request, tasks, doc_id)
    return doc
