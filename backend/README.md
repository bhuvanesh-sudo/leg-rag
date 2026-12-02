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

All settings come from environment variables, or a `backend/.env` file (loaded automatically if present; see `.gitignore`, it's never committed).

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

Set `ANSWER_MODEL` and `UTILITY_MODEL` to model names the provider offers. The defaults are Groq's gpt-oss models; Groq retired the Llama 3.x models on 16 August 2026. On Groq's free tier each gpt-oss model allows about 30 requests and 8,000 tokens a minute and 200,000 tokens a day. Other settings:

| Variable | Default | Meaning |
|---|---|---|
| `ANSWER_MODEL` | `openai/gpt-oss-120b` | Writes answers |
| `UTILITY_MODEL` | `openai/gpt-oss-20b` | Rewrites follow-ups, checks claims |
| `LLM_REASONING_EFFORT` | `low` | Sent as `reasoning_effort` to reasoning models; set it empty for providers that reject the field |
| `LLM_RPM` / `LLM_TPM` | `30` / `8000` | Requests / tokens per minute the client stays under, per model |
| `MAX_ANSWER_TOKENS` | `1500` | Longest answer, including the model's reasoning |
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

### Whole-answer evaluation

Two more commands measure the answering system, not just search:

```bash
python -m eval.run sweep        # picks ABSTAIN_THRESHOLD from search scores; uses no LLM tokens
python -m eval.run e2e          # real answers for 40 hand-written + 40 CUAD questions
python -m eval.run e2e --qa-only          # only the hand-written questions
python -m eval.run e2e --cuad 10 --fresh  # 10 CUAD questions, discard saved progress
```

`sweep` scores every hand-written question and every question of the 50-contract CUAD sample by
its top rerank score, and reports which threshold best separates "answer" from "Not found in this
document." It picks the threshold with the best *balanced* accuracy, so the many unanswerable CUAD
questions cannot push it too high. Set `ABSTAIN_THRESHOLD` to the value it recommends.

`e2e` uses four sample contracts in `samples/` and the questions in
`eval/datasets/qa_set.json` (10 per contract, each with a reference answer and the exact clause
text that answers it; 2 per contract are deliberately not answered by the contract). It reports:

- **Faithfulness**: share of answer claims the verifier found supported by their cited clause.
- **Citation precision / recall**: whether cited sources contain the right clause, and how much of
  it they cover.
- **Abstention accuracy**: answered when the contract has the answer, declined when it does not.
- **Answer correctness**: graded by the utility model against the reference answers.
- **Verifier sanity check**: share of deliberately falsified claims the verifier catches.

Groq's free tier allows about 200,000 tokens a day per model, roughly 40 answers. When either
model's daily limit is reached, or the provider fails three times in a row, `e2e` stops with exit
code 3 and keeps its progress; run the same command again later to continue. Questions that failed
are retried on the next run. Progress is kept per configuration (models, prompts, threshold,
question set, sample files), so changing any of them starts a separate run. Exit code 1 means no
question could be answered at all (check your key and `LLM_BASE_URL`).

## Analysis

Three features build on the same index. Each one runs as a background job: `POST` starts it
(202 while running, 200 with the stored result when a current one exists, `{"rerun": true}` to
force a fresh run) and `GET` polls its state (`running`, `ready` or `failed` with a readable
error). Results are cached per document content and prompt version, and cleared on reindex or
delete. A job cut off by a server restart is marked failed on the next start.

- **Risk scan** (`/documents/{id}/risk`): regular expressions flag candidate clauses across
  16 risk types (non-compete, auto-renewal, liability caps, unilateral amendment and so on),
  then the utility model confirms each candidate in batches of six and rates it HIGH, MEDIUM or
  LOW with a plain-English explanation. Quotes are only kept when they match the clause text,
  and every finding links to its page and highlight boxes.
- **Worry list** (`/documents/{id}/worry`): one call to the answer model turns the risk findings
  into a short prioritised list of what to ask about before signing, each item pointing back to
  the findings it rests on. It reuses a current risk scan instead of running a new one.
- **Compare** (`/compare`, body `{"doc_a", "doc_b"}`; poll with query parameters): retrieves
  the top passages from each document for five aspects (termination, liability, payment,
  intellectual property, confidentiality) and asks the answer model, in one call, how they
  differ and which side each difference favours. Citations point into either document.

A risk scan of a typical contract takes a few utility-model calls; the worry list and a
comparison take one answer-model call each, so all three fit the free Groq tier.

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
| POST/GET | `/documents/{id}/risk`     | Start / read the risk scan                |
| POST/GET | `/documents/{id}/worry`    | Start / read the worry list               |
| POST/GET | `/compare`                 | Start / read a comparison of two documents |
