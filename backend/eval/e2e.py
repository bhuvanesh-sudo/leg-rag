"""End-to-end evaluation: real questions through the real answer pipeline, with resumable progress.

Each finished question is appended to a JSON-lines checkpoint, so a run stopped by a provider's
daily limit continues where it left off when started again.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path

from eval.abstain import fresh_db
from eval.datasets.cuad import CuadContract
from eval.datasets.qa import QAItem
from eval.e2e_metrics import (
    abstained,
    citation_scores,
    cited_numbers,
    gold_flags_for_cuad,
    gold_flags_for_qa,
    plant_error,
)
from eval.index import build_eval_index, index_samples
from eval.progress import Progress
from legalrag.config import Settings
from legalrag.db import Database
from legalrag.generation.answer import AnswerDeps, answer_events
from legalrag.generation.llm import LLM, LLMError
from legalrag.generation.prompts import PROMPT_VERSION
from legalrag.ingest.chunker import MAX_CHARS, OVERLAP
from legalrag.retrieval.embedder import Embedder
from legalrag.schemas import Claim
from legalrag.verify.checker import verify_claims

JUDGE_PROMPT = Path(__file__).parent / "prompts" / "judge.md"
JUDGE_SCORES = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}


class ProviderLimit(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class E2EQuestion:
    id: str
    kind: str
    doc_id: str
    question: str
    answerable: bool
    reference_answer: str | None = None
    gold_quotes: list[str] = field(default_factory=list)
    answers: list[tuple[int, int]] = field(default_factory=list)
    chunk_spans: dict[int, list[tuple[int, int]]] = field(default_factory=dict)


def build_questions(
    qa: list[QAItem],
    contracts: list[CuadContract],
    embedder: Embedder,
    work_dir: Path,
    samples_dir: Path,
    n_cuad: int = 40,
    qa_only: bool = False,
    cuad_only: bool = False,
) -> tuple[Database, list[E2EQuestion]]:
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    db = fresh_db(work_dir / "e2e_index.db")
    questions: list[E2EQuestion] = []
    if not cuad_only and qa:
        doc_ids = index_samples(db, [i.doc for i in qa], samples_dir, embedder)
        questions += [
            E2EQuestion(i.id, "qa", doc_ids[i.doc], i.question, i.answerable,
                        i.reference_answer, list(i.gold_quotes))
            for i in qa
        ]
    if not qa_only and n_cuad > 0 and contracts:
        labeled = build_eval_index(db, contracts, embedder)
        rng = random.Random(42)
        yes = [q for q in labeled if q.answerable]
        no = [q for q in labeled if not q.answerable]
        picked = rng.sample(yes, min(n_cuad // 2, len(yes)))
        picked += rng.sample(no, min(n_cuad - n_cuad // 2, len(no)))
        questions += [
            E2EQuestion(q.id, "cuad", q.doc_id, q.query, q.answerable,
                        answers=list(q.answers), chunk_spans=q.chunk_spans)
            for q in picked
        ]
    return db, questions


def checkpoint_key(
    settings: Settings, questions: list[E2EQuestion], samples_dir: Path | None = None
) -> str:
    """Hash of everything that changes a question's result, so a changed setup starts afresh."""
    samples = {}
    if samples_dir is not None:
        for name in sorted(Path(samples_dir).glob("*.pdf")):
            samples[name.name] = hashlib.sha256(name.read_bytes()).hexdigest()
    material = json.dumps(
        {
            "settings": [
                settings.answer_model,
                settings.utility_model,
                settings.llm_reasoning_effort,
                settings.max_answer_tokens,
                settings.llm_base_url,
                settings.context_char_budget,
                settings.abstain_threshold,
                settings.embed_model,
                settings.rerank_model,
            ],
            "prompts": [PROMPT_VERSION, JUDGE_PROMPT.read_text(encoding="utf-8")],
            "chunker": [MAX_CHARS, OVERLAP],
            "samples": samples,
            "questions": [asdict(q) for q in questions],
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(material.encode()).hexdigest()[:12]


def read_checkpoint(path: Path) -> dict[str, dict]:
    done: dict[str, dict] = {}
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue  # a line cut off by a crash; that question runs again
        done[rec["id"]] = rec
    return done


def _judge(q: E2EQuestion, answer: str, llm: LLM, model: str) -> float | None:
    """Grade an answer against the reference; None when the judge cannot give a verdict."""
    messages = [
        {"role": "system", "content": JUDGE_PROMPT.read_text(encoding="utf-8").strip()},
        {
            "role": "user",
            "content": f"Question: {q.question}\n\nReference answer: {q.reference_answer}\n\n"
            f"Answer to grade: {answer}",
        },
    ]
    for max_tokens in (600, 1500):  # reasoning models can spend a small budget before answering
        try:
            raw = llm.complete(messages, model=model, max_tokens=max_tokens, json_mode=True)
            verdict = str(json.loads(raw).get("verdict", "")).strip().lower()
        except LLMError as exc:
            if exc.code == "rate_limited":
                raise ProviderLimit(exc.message) from exc
            return None
        except (ValueError, AttributeError):
            continue
        if verdict in JUDGE_SCORES:
            return JUDGE_SCORES[verdict]
    return None


def _evaluate(conn, q: E2EQuestion, deps: AnswerDeps) -> dict:
    result = None
    for event, data in answer_events(conn, q.question, [q.doc_id], [], deps):
        if event == "error":
            if data["code"] == "rate_limited":
                raise ProviderLimit(data["message"])
            return {"id": q.id, "kind": q.kind, "error": data["code"], "message": data["message"]}
        if event == "done":
            result = data["result"]
    if "rate_limited" in result.get("verify_errors", []):
        raise ProviderLimit("The LLM provider's usage limit was reached while checking claims.")
    answer = result["answer"]
    if not answer.strip():
        return {"id": q.id, "kind": q.kind, "error": "empty_answer",
                "message": "The model returned an empty answer."}
    claims = result["verification"]["claims"]
    is_abstained = abstained(answer)
    # Exactly the text the answer model saw for each source, and the chunks it came from.
    texts = {int(n): t for n, t in result["source_texts"].items()}
    covers = {s["n"]: s.get("covers") or [s["chunk_id"]] for s in result["sources"]}
    cited = cited_numbers(claims)  # numbers that match no source count against precision
    shown_cited = [n for n in cited if n in texts]

    precision = recall = correctness = None
    judge_error = False
    if q.answerable and not is_abstained:
        if q.kind == "qa":
            flags, _ = gold_flags_for_qa(texts, q.gold_quotes)
            _, found = gold_flags_for_qa({n: texts[n] for n in shown_cited}, q.gold_quotes)
            precision, recall = citation_scores(cited, flags, found, len(q.gold_quotes))
        else:
            spans = {n: [s for cid in covers[n] for s in q.chunk_spans.get(cid, [])] for n in texts}
            flags, _ = gold_flags_for_cuad(spans, q.answers)
            _, recall = gold_flags_for_cuad({n: spans[n] for n in shown_cited}, q.answers)
            precision, _ = citation_scores(cited, flags, 0, 0)
    if q.kind == "qa" and q.answerable:
        if is_abstained:
            correctness = 0.0
        else:
            correctness = _judge(q, answer, deps.llm, deps.settings.utility_model)
            judge_error = correctness is None

    return {
        "id": q.id,
        "kind": q.kind,
        "answerable": q.answerable,
        "abstained": is_abstained,
        "supported": result["verification"]["supported"],
        "total_claims": result["verification"]["total"],
        "unverified_claims": sum(c["verdict"] == "unverified" for c in claims),
        "precision": precision,
        "recall": recall,
        "correctness": correctness,
        "judge_error": judge_error,
        "answer": answer,
        "claims": claims,
        "source_texts": {str(n): t for n, t in texts.items()},
    }


MAX_CONSECUTIVE_ERRORS = 3


def run_e2e(
    db: Database,
    questions: list[E2EQuestion],
    deps: AnswerDeps,
    checkpoint: Path,
    progress: bool = False,
) -> list[dict]:
    """Answer every question not yet finished in `checkpoint` (earlier errors are retried).

    Raises ProviderLimit when the provider's limit is reached or it fails repeatedly; everything
    finished so far is already saved.
    """
    checkpoint = Path(checkpoint)
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    done = read_checkpoint(checkpoint)
    todo = [q for q in questions if q.id not in done or "error" in done[q.id]]
    bar = Progress(len(todo), "e2e") if progress else None
    if checkpoint.exists() and checkpoint.stat().st_size:
        with open(checkpoint, "rb") as f:
            f.seek(-1, 2)
            needs_newline = f.read(1) != b"\n"
    else:
        needs_newline = False
    consecutive = 0
    with db.session() as conn, open(checkpoint, "a", encoding="utf-8") as out:
        if needs_newline:
            out.write("\n")
        for q in todo:
            rec = _evaluate(conn, q, deps)
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            done[q.id] = rec
            if bar:
                note = f"error: {rec['error']}" if "error" in rec else (
                    "declined" if rec["abstained"]
                    else f"{rec['supported']}/{rec['total_claims']} claims supported"
                )
                bar.step(f"{q.id} {note}")
            consecutive = consecutive + 1 if "error" in rec else 0
            if consecutive >= MAX_CONSECUTIVE_ERRORS:
                raise ProviderLimit(
                    f"The LLM provider keeps failing ({rec['error']}: {rec.get('message', '')})."
                )
    return [done[q.id] for q in questions if q.id in done]


def verifier_sanity(records: list[dict], llm: LLM, model: str, limit: int = 30) -> dict:
    n = flagged = 0
    for rec in records:
        if n >= limit or "error" in rec:
            continue
        claim = next((c for c in rec.get("claims", []) if c["verdict"] == "supported"), None)
        planted = plant_error(claim["text"]) if claim else None
        if planted is None:
            continue
        texts = {int(k): v for k, v in rec["source_texts"].items()}
        probe = Claim(text=planted, start=0, end=len(planted), sources=claim["sources"],
                      verdict="unverified")
        errors: list[str] = []
        [checked] = verify_claims([probe], texts, llm, model, errors)
        if "rate_limited" in errors:
            raise ProviderLimit("The LLM provider's usage limit was reached during the sanity check.")
        if errors:
            continue  # the verifier could not run; this probe says nothing about it
        n += 1
        flagged += checked.verdict in {"unsupported", "partially_supported"}
    return {"n": n, "flagged": flagged, "rate": flagged / n if n else None}
