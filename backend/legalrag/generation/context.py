"""Turn retrieval results into numbered sources and a context block that fits a size budget."""

from __future__ import annotations

from legalrag.generation.prompts import load_prompt
from legalrag.schemas import RetrievalResult, Source


def _label(source: Source) -> str:
    page = f"p. {source.page_start}"
    return f"{source.section_path} · {page}" if source.section_path else page


def build_sources(
    result: RetrievalResult, budget: int
) -> tuple[list[Source], str, dict[int, str]]:
    """Return (sources, context block, source number -> the exact text shown for it).

    Results are taken in rank order; each uses its expanded context when that fits the remaining
    budget, else its own chunk text, else it is skipped. The first result is always included,
    cut to the budget if necessary.
    """
    sources: list[Source] = []
    texts: dict[int, str] = {}
    remaining = budget
    for i, hit in enumerate(result.chunks):
        covers = [hit.chunk.id]
        if hit.context and len(hit.context) <= remaining:
            text = hit.context
            covers += hit.sibling_ids
        elif len(hit.chunk.text) <= remaining:
            text = hit.chunk.text
        elif i == 0:
            text = hit.chunk.text[:remaining]
        else:
            continue
        n = len(sources) + 1
        c = hit.chunk
        sources.append(
            Source(
                n=n,
                chunk_id=c.id,
                doc_id=c.doc_id,
                section_path=c.section_path,
                clause_ref=c.clause_ref,
                page_start=c.page_start,
                page_end=c.page_end,
                bboxes=c.bboxes,
                covers=covers,
            )
        )
        texts[n] = text
        remaining -= len(text)
        if remaining <= 0:
            break
    context = "\n\n".join(
        f'<source n="{s.n}">\n[{s.n}] {_label(s)}\n{texts[s.n]}\n</source>' for s in sources
    )
    return sources, context, texts


def answer_messages(question: str, context: str, history: list[dict]) -> list[dict]:
    return [
        {"role": "system", "content": load_prompt("answer")},
        *({"role": h["role"], "content": h["content"]} for h in history),
        {"role": "user", "content": f"Sources:\n\n{context}\n\nQuestion: {question}"},
    ]
