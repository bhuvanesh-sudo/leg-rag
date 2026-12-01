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
python -m pytest -m slow    # real models; the LLM test also needs GROQ_API_KEY
python -m ruff check .
```

## Answers and chat

Answers are written by an LLM from the retrieved clauses, cite them as `[1]`, `[2]`…, and every
claim is checked against the clause it cites.

### Choosing the LLM provider

Any OpenAI-compatible API works. Groq is the default; set your key and go:

```powershell
$env:GROQ_API_KEY = "gsk_..."      # or LLM_API_KEY
```

| Provider | `LLM_BASE_URL` | Key needed |
|---|---|---|
| Groq (default) | `https://api.groq.com/openai/v1` | yes |
| Google Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | yes |
| OpenRouter | `https://openrouter.ai/api/v1` | yes |
| Ollama (local) | `http://localhost:11434/v1` | no |

Set `ANSWER_MODEL` and `UTILITY_MODEL` to model names the provider offers. Other settings:

| Variable | Default | Meaning |
|---|---|---|
| `ANSWER_MODEL` | `llama-3.3-70b-versatile` | Writes answers |
| `UTILITY_MODEL` | `llama-3.1-8b-instant` | Rewrites follow-ups, checks claims |
| `LLM_RPM` / `LLM_TPM` | `30` / `6000` | Requests / tokens per minute the client stays under, per model |
| `MAX_ANSWER_TOKENS` | `800` | Longest answer |
| `CONTEXT_CHAR_BUDGET` | `12000` | Most clause text sent with a question |
| `ABSTAIN_THRESHOLD` | `-2.0` | Below this rerank score the answer is "Not found in this document." |

The server refuses to start without a key unless `LLM_BASE_URL` points at localhost.

### Asking a question

```powershell
curl.exe -X POST http://localhost:8000/chats -H "Content-Type: application/json" -d '{\"doc_ids\": [\"3f2a9c1b7d4e\"]}'
# -> {"id": "a1b2c3d4e5f6", "title": "New chat", ...}

curl.exe -N -X POST http://localhost:8000/chats/a1b2c3d4e5f6/messages -H "Content-Type: application/json" -d '{\"question\": \"Can either party terminate early?\"}'
```

The answer streams as Server-Sent Events, in this order:

```text
event: token          data: {"text": "Yes. Either party may"}        (many of these)
event: sources        data: {"sources": [{"n": 1, "chunk_id": 12, "section_path": "ARTICLE 11 … › 11.2 …", "page_start": 2, "bboxes": [...]}]}
event: verification   data: {"claims": [{"text": "…", "sources": [1], "verdict": "supported", "quote": "…"}], "supported": 2, "total": 2}
event: done           data: {"result": {...}, "message_id": 42}
```

If something fails you get one `event: error` with `{"code", "message"}` as the last event, possibly
after some `token` events (discard that partial text), and nothing is saved. Codes: `rate_limited`,
`provider_error`, `bad_response`, `timeout`, `internal_error`. Claim verdicts: `supported`, `partially_supported`, `unsupported`, `uncited`,
`invalid_citation`, `unverified` (the checker could not run).

## Evaluation

Retrieval quality is measured on [CUAD](https://www.atticusprojectai.org/cuad), a public set of
510 real contracts where lawyers marked the clauses for 41 clause types (CC BY 4.0). The harness
uses a fixed 50-contract sample of CUAD's test split (`eval/datasets/cuad_subset.json`).

```bash
python -m eval.run retrieval                          # all five configs on the 50 contracts
python -m eval.run retrieval --configs bm25,dense     # just these configs
python -m eval.run retrieval --contracts 10 --limit 100   # quicker: 10 contracts, 100 questions
```

The first run downloads CUAD (about 18 MB, into `eval/.cache/`) and the models. Each run:

- indexes the contracts into a throwaway database (your document library is not touched);
- saves the results as an eval run (see `GET /eval/runs`);
- writes `eval/reports/<date>-retrieval.md`, a chart, and `eval/reports/latest.md`.

Configs: `bm25`, `dense`, `hybrid_rrf`, `hybrid_rrf_rerank`, `hybrid_rrf_rerank_expand`.
A chunk counts as a correct hit when it overlaps a lawyer-marked answer. Metrics:

- **recall@k**: share of those chunks found in the top k results.
- **MRR**: 1 / rank of the first correct result.
- **nDCG@5**: how well the top 5 are ordered.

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
| POST   | `/chats`                     | Start a chat over one or more documents   |
| GET    | `/chats`, `/chats/{id}`      | List chats / one chat with its messages   |
| DELETE | `/chats/{id}`                | Delete a chat                             |
| POST   | `/chats/{id}/messages`       | Ask a question (streamed answer)          |
| GET    | `/eval/runs`, `/eval/runs/{id}` | Stored evaluation runs                 |
