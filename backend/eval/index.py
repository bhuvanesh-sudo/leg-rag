"""Index CUAD contracts into a throwaway database and label gold chunks."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from eval.datasets.cuad import CuadContract
from legalrag.db import Database
from legalrag.documents import insert_document, replace_chunks, set_status
from legalrag.ingest.chunker import blocks_from_text, chunk_blocks
from legalrag.ingest.pdf import parse_pdf
from legalrag.retrieval.embedder import Embedder


@dataclass
class LabeledQuery:
    id: str
    doc_id: str
    category: str
    query: str
    gold: frozenset[int]  # chunks overlapping an answer (diagnostics)
    answerable: bool
    answers: list[tuple[int, int]] = field(default_factory=list)
    # chunk id -> document spans it covers (body span, plus repeated heading span); shared per doc
    chunk_spans: dict[int, list[tuple[int, int]]] = field(default_factory=dict)


def overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Half-open interval overlap."""
    return a[0] < b[1] and b[0] < a[1]


def build_eval_index(
    db: Database, contracts: list[CuadContract], embedder: Embedder
) -> list[LabeledQuery]:
    queries: list[LabeledQuery] = []
    for i, contract in enumerate(contracts):
        doc_id = f"cuad-{i:03d}"
        drafts = chunk_blocks(blocks_from_text(contract.text), 0.0)
        embeddings = embedder.embed_documents([d.text for d in drafts])
        sha = hashlib.sha256(f"{doc_id}:{contract.text}".encode()).hexdigest()
        with db.session() as conn:
            insert_document(conn, id=doc_id, filename=contract.title, sha256=sha)
            ids = replace_chunks(conn, doc_id, drafts, embeddings)
            set_status(conn, doc_id, "ready", num_pages=1)
        chunk_spans = {
            cid: [(d.char_start, d.char_end)] + ([d.prefix_span] if d.prefix_span else [])
            for cid, d in zip(ids, drafts, strict=True)
        }
        for q in contract.questions:
            gold = frozenset(
                cid for cid, spans in chunk_spans.items()
                if any(overlaps(s, a) for s in spans for a in q.answers)
            )
            queries.append(
                LabeledQuery(
                    q.id, doc_id, q.category, q.query, gold, q.answerable,
                    list(q.answers), chunk_spans,
                )
            )
    return queries


def index_samples(
    db: Database, docs: list[str], samples_dir: Path, embedder: Embedder
) -> dict[str, str]:
    """Ingest sample PDFs through the real PDF pipeline; return file name -> doc id."""
    ids: dict[str, str] = {}
    for name in sorted(set(docs)):
        doc_id = f"sample-{Path(name).stem}"
        parsed = parse_pdf(Path(samples_dir) / name, ocr=False)
        drafts = chunk_blocks(parsed.blocks, parsed.body_font_size)
        embeddings = embedder.embed_documents([d.text for d in drafts])
        sha = hashlib.sha256(f"{doc_id}:{name}".encode()).hexdigest()
        with db.session() as conn:
            insert_document(conn, id=doc_id, filename=name, sha256=sha)
            replace_chunks(conn, doc_id, drafts, embeddings)
            set_status(conn, doc_id, "ready", num_pages=parsed.num_pages)
        ids[name] = doc_id
    return ids
