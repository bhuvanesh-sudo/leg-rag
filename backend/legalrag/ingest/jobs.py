"""Upload validation and the background ingestion job."""

from __future__ import annotations

import hashlib
import logging
import uuid

from legalrag.config import Settings
from legalrag.db import Database
from legalrag.documents import (
    get_document,
    get_document_by_sha,
    insert_document,
    replace_chunks,
    set_status,
)
from legalrag.ingest.chunker import chunk_blocks
from legalrag.ingest.pdf import IngestError, parse_pdf
from legalrag.retrieval.embedder import Embedder
from legalrag.schemas import Document

logger = logging.getLogger(__name__)

INTERRUPTED = "Interrupted by a server restart. Re-index to retry."


class UploadRejected(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def create_document(
    db: Database, settings: Settings, filename: str, data: bytes
) -> tuple[Document, bool]:
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise UploadRejected(413, f"File exceeds the {settings.max_upload_mb} MB upload limit.")
    if not data.startswith(b"%PDF-"):
        raise UploadRejected(400, "Only PDF files are supported.")
    sha = hashlib.sha256(data).hexdigest()
    with db.session() as conn:
        existing = get_document_by_sha(conn, sha)
        if existing is not None:
            return existing, False
        doc_id = uuid.uuid4().hex[:12]
        settings.uploads_dir.mkdir(parents=True, exist_ok=True)
        path = settings.uploads_dir / f"{doc_id}.pdf"
        path.write_bytes(data)
        try:
            doc = insert_document(conn, id=doc_id, filename=filename, sha256=sha)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
    return doc, True


def ingest_document(
    db: Database, settings: Settings, embedder: Embedder, doc_id: str
) -> Document | None:
    """Parse, chunk, embed and index one uploaded document.

    Never raises. Returns None if the document no longer exists.
    """
    try:
        with db.session() as conn:
            if get_document(conn, doc_id) is None:
                return None
            set_status(conn, doc_id, "parsing")
        parsed = parse_pdf(settings.uploads_dir / f"{doc_id}.pdf")
        drafts = chunk_blocks(parsed.blocks, parsed.body_font_size)
        if not drafts:
            raise IngestError("No indexable text found in this PDF.")
        with db.session() as conn:
            set_status(conn, doc_id, "indexing")
        embeddings = embedder.embed_documents([d.text for d in drafts])
        with db.session() as conn:
            replace_chunks(conn, doc_id, drafts, embeddings)
            set_status(
                conn, doc_id, "ready", num_pages=parsed.num_pages, warnings=parsed.warnings
            )
    except IngestError as exc:
        _fail(db, doc_id, exc.message)
    except Exception as exc:  # noqa: BLE001 - any failure must land on the document
        try:
            _fail(db, doc_id, f"Indexing failed: {exc}")
        except Exception:  # noqa: BLE001 - e.g. the database is unavailable
            logger.exception("Could not record ingestion failure for %s", doc_id)
    with db.session() as conn:
        return get_document(conn, doc_id)


def _fail(db: Database, doc_id: str, message: str) -> None:
    with db.session() as conn:
        set_status(conn, doc_id, "failed", error=message)


def recover_interrupted(db: Database) -> int:
    with db.session() as conn:
        cur = conn.execute(
            "UPDATE documents SET status = 'failed', error = ? "
            "WHERE status IN ('queued', 'parsing', 'indexing')",
            [INTERRUPTED],
        )
        return cur.rowcount
