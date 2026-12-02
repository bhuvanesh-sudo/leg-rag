from pathlib import Path

from legalrag.analysis.patterns import RISK_PATTERNS, find_candidates
from legalrag.ingest.chunker import chunk_blocks
from legalrag.ingest.pdf import parse_pdf
from legalrag.schemas import Chunk

SAMPLES_DIR = Path(__file__).parents[1] / "samples"


def mk(i, text):
    return Chunk(
        id=i,
        doc_id="d",
        ord=i,
        text=text,
        section_path="",
        clause_ref=None,
        page_start=1,
        page_end=1,
        bboxes=[],
        parent_group=None,
    )


def test_every_chunk_scanned_and_multiple_types_kept():
    chunks = [
        mk(1, "11.2 Either party may terminate this Agreement without cause on 30 days notice."),
        mk(2, "The parties waive any right to a jury trial and submit to arbitration in Zurich."),
        mk(3, "Fees are payable monthly."),
        mk(4, "Employee shall not compete with the Company and shall not solicit its customers."),
    ]
    got = {c.chunk.id: c.types for c in find_candidates(chunks)}
    assert got[1] == ["Termination Without Cause"]
    assert got[2] == ["Mandatory Arbitration", "Jury Waiver"]
    assert 3 not in got
    assert got[4] == ["Non-Compete", "Non-Solicitation"]


def test_patterns_keys():
    assert list(RISK_PATTERNS)[:3] == ["Non-Compete", "Non-Solicitation", "Mandatory Arbitration"]
    assert len(RISK_PATTERNS) == 16


def test_sample_contracts_yield_candidates():
    for name in ("supply_agreement.pdf", "non_compete_agreement.pdf"):
        p = parse_pdf(SAMPLES_DIR / name, ocr=False)
        drafts = chunk_blocks(p.blocks, p.body_font_size)
        chunks = [Chunk(**d.model_dump(), id=i, doc_id="d") for i, d in enumerate(drafts)]
        types = {t for c in find_candidates(chunks) for t in c.types}
        assert len(types) >= 4
