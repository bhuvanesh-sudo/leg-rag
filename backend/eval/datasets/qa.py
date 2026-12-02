"""The hand-written question set over the four sample contracts."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from legalrag.ingest.pdf import parse_pdf

QA_FILE = Path(__file__).parent / "qa_set.json"


@dataclass
class QAItem:
    id: str
    doc: str
    question: str
    reference_answer: str
    gold_quotes: list[str] = field(default_factory=list)
    answerable: bool = True


def load_qa(path: Path | None = None) -> list[QAItem]:
    import eval.datasets.qa as module  # read QA_FILE at call time so tests can point it elsewhere

    data = json.loads(Path(path or module.QA_FILE).read_text(encoding="utf-8"))
    return [QAItem(**item) for item in data["items"]]


def normalise(text: str) -> str:
    return " ".join(text.split())


def extracted_text(pdf: Path) -> str:
    return "\n\n".join(b.text for b in parse_pdf(Path(pdf), ocr=False).blocks)
