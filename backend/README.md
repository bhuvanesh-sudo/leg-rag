# LegalRAG backend (v2)

FastAPI service that ingests contract PDFs into a single SQLite database and retrieves clauses
with a hybrid pipeline: BM25 (FTS5) + dense vectors (sqlite-vec) → Reciprocal Rank Fusion →
cross-encoder rerank → sibling expansion.

## Install

Python 3.10 or newer.

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -e ".[dev]"
```

The first server start downloads the embedding and reranking models (about 200 MB) from
Hugging Face.

## Run

```bash
uvicorn legalrag.api.app:create_app --factory --reload --port 8000
```

Interactive API docs: http://localhost:8000/docs

## Configuration

All settings come from environment variables (or a `.env` file you export yourself).

| Variable        | Default                                  | Meaning                                  |
|-----------------|------------------------------------------|------------------------------------------|
| `DATA_DIR`      | `data`                                   | Holds `legalrag.db` and `uploads/`       |
| `EMBED_MODEL`   | `BAAI/bge-small-en-v1.5`                 | Sentence-transformers embedding model    |
| `RERANK_MODEL`  | `cross-encoder/ms-marco-MiniLM-L-6-v2`   | Cross-encoder used for reranking         |
| `MAX_UPLOAD_MB` | `25`                                     | Largest accepted PDF                     |
| `CORS_ORIGINS`  | `["http://localhost:5173"]`              | JSON list of allowed browser origins     |

Scanned pages are read with OCR only when Tesseract is installed and on `PATH`; otherwise they
are skipped and listed in the document's `warnings`.

## Tests

```bash
python -m pytest            # fast suite: fake models, no downloads
python -m pytest -m slow    # end-to-end with the real models (downloads them)
python -m ruff check .
```

## Example

```bash
curl -F "file=@contract.pdf" http://localhost:8000/documents
# → {"document": {"id": "3f2a9c1b7d4e", "status": "queued", ...}, "duplicate": false}

curl http://localhost:8000/documents/3f2a9c1b7d4e        # poll until "status": "ready"

curl -X POST http://localhost:8000/search -H "Content-Type: application/json" \
  -d '{"query": "Can either party terminate early?", "doc_ids": ["3f2a9c1b7d4e"]}'
```

`/search` returns the top clauses with section paths, pages and bounding boxes, plus a `trace`
showing each stage's ranking (bm25, dense, fused, reranked). Pass a `config` object to compare
setups, for example `{"use_dense": false, "fusion": "none", "rerank": false}` for BM25 only.

## Endpoints

| Method | Path                         | Purpose                                   |
|--------|------------------------------|-------------------------------------------|
| POST   | `/documents`                 | Upload a PDF (multipart field `file`)     |
| GET    | `/documents`                 | List documents, newest first              |
| GET    | `/documents/{id}`            | One document and its ingestion status     |
| GET    | `/documents/{id}/file`       | The original PDF                          |
| DELETE | `/documents/{id}`            | Remove the document, its chunks and file  |
| POST   | `/documents/{id}/reindex`    | Parse and index again                     |
| POST   | `/search`                    | Run the retrieval pipeline                |
