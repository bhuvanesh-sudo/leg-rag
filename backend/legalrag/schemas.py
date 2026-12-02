"""Pydantic models shared across backend modules."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

BBox = tuple[float, float, float, float]


class PageBoxes(BaseModel):
    page: int
    bbox: BBox


class ChunkDraft(BaseModel):
    ord: int
    text: str
    section_path: str
    clause_ref: str | None
    page_start: int
    page_end: int
    bboxes: list[PageBoxes]
    parent_group: int | None
    char_start: int = 0
    char_end: int = 0
    # Document offsets of the heading text repeated at the top of a split piece, if any.
    prefix_span: tuple[int, int] | None = None


DocumentStatus = Literal["queued", "parsing", "indexing", "ready", "failed"]


class Document(BaseModel):
    id: str
    filename: str
    sha256: str
    num_pages: int | None
    status: DocumentStatus
    error: str | None
    warnings: list[str]
    created_at: str


class Chunk(ChunkDraft):
    id: int
    doc_id: str


class StageHit(BaseModel):
    chunk_id: int
    rank: int
    score: float


class RetrievalConfig(BaseModel):
    use_bm25: bool = True
    use_dense: bool = True
    fusion: Literal["rrf", "none"] = "rrf"
    rerank: bool = True
    expand_siblings: bool = True
    candidate_k: int = Field(30, ge=1, le=200)
    rerank_k: int = Field(20, ge=1, le=200)
    final_k: int = Field(5, ge=1, le=50)
    rrf_k: int = Field(60, ge=1)


class RetrievalTrace(BaseModel):
    bm25: list[StageHit] = []
    dense: list[StageHit] = []
    fused: list[StageHit] = []
    reranked: list[StageHit] = []


class RetrievedChunk(BaseModel):
    chunk: Chunk
    score: float
    context: str
    sibling_ids: list[int]


class RetrievalResult(BaseModel):
    chunks: list[RetrievedChunk]
    trace: RetrievalTrace


class EvalRun(BaseModel):
    id: int
    kind: str
    dataset: str
    config: dict
    prompt_version: str | None
    git_sha: str | None
    metrics: dict
    created_at: str


class Source(BaseModel):
    n: int
    chunk_id: int
    doc_id: str
    section_path: str
    clause_ref: str | None
    page_start: int
    page_end: int
    bboxes: list[PageBoxes]
    covers: list[int] = []  # chunk ids whose text was shown for this source (chunk + siblings)


Verdict = Literal[
    "supported", "partially_supported", "unsupported", "uncited", "invalid_citation", "unverified"
]


class Claim(BaseModel):
    text: str
    start: int
    end: int
    sources: list[int]
    verdict: Verdict
    quote: str = ""


class Verification(BaseModel):
    claims: list[Claim]
    supported: int
    total: int


class Message(BaseModel):
    id: int
    chat_id: str
    role: Literal["user", "assistant"]
    content: str
    rewritten_query: str | None
    sources: list[Source]
    verification: Verification | None
    prompt_version: str | None
    created_at: str


class Chat(BaseModel):
    id: str
    title: str
    doc_ids: list[str]
    created_at: str


class ChatDetail(Chat):
    messages: list[Message]


AnalysisStatus = Literal["running", "ready", "failed"]


class AnalysisState(BaseModel):
    kind: str
    status: AnalysisStatus
    error: str | None
    result: dict | None
    prompt_version: str
    updated_at: str


Severity = Literal["HIGH", "MEDIUM", "LOW"]


class RiskFinding(BaseModel):
    id: int
    clause_type: str
    severity: Severity
    explanation: str
    quote: str | None
    chunk_id: int
    section_path: str
    clause_ref: str | None
    page_start: int
    page_end: int
    bboxes: list[PageBoxes]


class RiskReport(BaseModel):
    doc_id: str
    findings: list[RiskFinding]
    counts: dict[str, int]
    chunks_scanned: int
    candidates: int


class WorryItem(BaseModel):
    priority: int
    title: str
    why: str
    ask: str
    finding_ids: list[int]


class WorryReport(BaseModel):
    doc_id: str
    summary: str
    items: list[WorryItem]


class CompareSource(BaseModel):
    n: int
    chunk_id: int
    section_path: str
    clause_ref: str | None
    page_start: int
    bboxes: list[PageBoxes]


class CompareDifference(BaseModel):
    change: str
    favours: Literal["a", "b", "neutral"]
    a: list[int]
    b: list[int]


class CompareAspect(BaseModel):
    aspect: str
    label: str
    summary: str
    differences: list[CompareDifference]
    sources_a: list[CompareSource]
    sources_b: list[CompareSource]


class CompareReport(BaseModel):
    doc_a: str
    doc_b: str
    aspects: list[CompareAspect]
