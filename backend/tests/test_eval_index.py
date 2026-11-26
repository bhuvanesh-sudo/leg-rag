from pathlib import Path

from eval.datasets.cuad import CuadContract, CuadQuestion, load_cuad
from eval.index import build_eval_index, overlaps
from legalrag.documents import get_chunks

MINI = Path(__file__).parent / "fixtures" / "cuad_mini.json"


def _norm(s: str) -> str:
    return " ".join(s.split())


def test_overlap_is_half_open():
    assert overlaps((0, 10), (9, 12))
    assert not overlaps((0, 10), (10, 12))
    assert not overlaps((5, 6), (0, 5))


def test_gold_chunks_contain_answer_text(db, embedder):
    contracts = load_cuad(MINI)
    queries = build_eval_index(db, contracts, embedder)
    assert len(queries) == 82 and {q.doc_id for q in queries} == {"cuad-000", "cuad-001"}
    with db.session() as c:
        for q in (q for q in queries if q.answerable):
            assert q.gold
            text = " ".join(ch.text for ch in get_chunks(c, list(q.gold)).values())
            contract = contracts[int(q.doc_id[-3:])]
            s, e = next(cq for cq in contract.questions if cq.id == q.id).answers[0]
            assert _norm(contract.text[s:e])[:20] in _norm(text)
    assert all(not q.gold for q in queries if not q.answerable)


def test_answers_spanning_two_chunks_label_both(db, embedder):
    para = " ".join(f"Sentence {i} describes obligation {i} of the supplier." for i in range(80))
    text = f"1. Supply.\n\n{para}"
    s = text.index("Sentence 20 ")
    contract = CuadContract("T", text, [CuadQuestion("q", "Cat", "Cat. d", [(s, s + 1500)])])
    [q] = build_eval_index(db, [contract], embedder)
    assert len(q.gold) >= 2


def test_answer_inside_repeated_heading_is_labelled(db, embedder):
    head = "8. Governing Law. The laws of Delaware govern this Addendum."
    para = " ".join(f"Sentence {i} sets out dispute step {i} for the parties." for i in range(40))
    text = f"{head}\n\n{para}"
    s = text.index("The laws of Delaware")
    contract = CuadContract("T", text, [CuadQuestion("q", "Governing Law", "GL. d", [(s, s + 30)])])
    [q] = build_eval_index(db, [contract], embedder)
    assert len(q.gold) >= 2


def test_queries_carry_answers_and_chunk_spans(db, embedder):
    contracts = load_cuad(MINI)
    queries = build_eval_index(db, contracts, embedder)
    q = next(q for q in queries if q.answerable)
    contract = contracts[int(q.doc_id[-3:])]
    assert q.answers == next(cq for cq in contract.questions if cq.id == q.id).answers
    assert q.gold <= set(q.chunk_spans)
    with db.session() as c:
        ids = {r[0] for r in c.execute("select id from chunks where doc_id=?", [q.doc_id])}
    assert set(q.chunk_spans) == ids
