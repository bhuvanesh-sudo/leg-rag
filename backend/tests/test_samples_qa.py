from collections import Counter
from pathlib import Path

import pymupdf

from eval.datasets.make_samples import SAMPLES, render_pdf
from eval.datasets.qa import extracted_text, load_qa, normalise

SAMPLES_DIR = Path(__file__).parents[1] / "samples"


def test_render_pdf_roundtrip(tmp_path):
    text = "1. Term. Two years.\n\n" + " ".join(f"Sentence {i} of a long clause." for i in range(400))
    pdf = render_pdf(text, tmp_path / "x.pdf")
    got = normalise(extracted_text(pdf))
    assert got.startswith("1. Term. Two years.") and "Sentence 399 of a long clause." in got
    assert "Sentence 0 of a long clause." in got
    assert pymupdf.open(pdf).page_count >= 2


def test_qa_set_shape():
    items = load_qa()
    assert len(items) == 40 and len({i.id for i in items}) == 40
    by_doc = Counter(i.doc for i in items)
    assert set(by_doc) == set(SAMPLES) and set(by_doc.values()) == {10}
    for doc in SAMPLES:
        assert sum(not i.answerable for i in items if i.doc == doc) >= 2
    assert all(bool(i.gold_quotes) == i.answerable for i in items)
    assert all(i.reference_answer == "Not found in this document." for i in items if not i.answerable)


def test_gold_quotes_exist_in_extracted_text():
    texts = {doc: normalise(extracted_text(SAMPLES_DIR / doc)) for doc in SAMPLES}
    missing = [
        (i.id, q) for i in load_qa() for q in i.gold_quotes if normalise(q) not in texts[i.doc]
    ]
    assert missing == []
