from legalrag.ingest.chunker import Heading, blocks_from_text, chunk_blocks, detect_heading
from legalrag.ingest.pdf import parse_pdf
from legalrag.text import split_sentences


def test_detect_heading_rules():
    assert detect_heading("ARTICLE 11 TERM AND TERMINATION", 13, 10) == Heading(
        1, "ARTICLE 11", "ARTICLE 11 TERM AND TERMINATION"
    )
    assert detect_heading("11.2 Termination for Convenience. Either party may", 10, 10) == Heading(
        2, "11.2", "11.2 Termination for Convenience"
    )
    assert detect_heading("(a) Late payments accrue interest", 10, 10) is None
    assert detect_heading("MASTER SERVICES AGREEMENT", 16, 10) == Heading(
        1, None, "MASTER SERVICES AGREEMENT"
    )
    assert detect_heading("CONFIDENTIAL", 10, 10) is None


def test_section_paths_and_list_items_stay_in_clause(contract_pdf):
    p = parse_pdf(contract_pdf, ocr=False)
    chunks = chunk_blocks(p.blocks, p.body_font_size)
    c112 = next(c for c in chunks if c.clause_ref == "11.2")
    assert c112.section_path == "ARTICLE 11 TERM AND TERMINATION › 11.2 Termination for Convenience"
    assert c112.page_start == c112.page_end == 2 and c112.bboxes[0].page == 2
    c12 = next(c for c in chunks if c.clause_ref == "1.2")
    assert "(a) Late payments" in c12.text
    assert [c.ord for c in chunks] == list(range(len(chunks)))
    assert not any(c.text == "ARTICLE 11 TERM AND TERMINATION" for c in chunks)


def test_long_clause_splits_with_heading_prefix_and_overlap(contract_pdf):
    p = parse_pdf(contract_pdf, ocr=False)
    parts = [c for c in chunk_blocks(p.blocks, p.body_font_size) if c.clause_ref == "12.1"]
    assert len(parts) >= 3
    assert all(c.text.startswith("12.1 Limitation of Liability.") for c in parts)
    assert all(len(c.text) <= 1200 for c in parts)
    assert len({c.parent_group for c in parts}) == 1 and parts[0].parent_group == parts[0].ord
    last_sentence = split_sentences(parts[0].text.split("\n\n", 1)[1])[-1]
    assert last_sentence in parts[1].text


def test_no_headings_still_chunks(plain_letter_pdf):
    p = parse_pdf(plain_letter_pdf, ocr=False)
    chunks = chunk_blocks(p.blocks, p.body_font_size)
    assert chunks and all(c.section_path == "" and c.clause_ref is None for c in chunks)


def test_blocks_from_text_offsets_match_original():
    text = "1. Term. Two years.\n\n\n2. Fees. Monthly."
    blocks = blocks_from_text(text)
    assert [text[b.char_start : b.char_start + len(b.text)] for b in blocks] == [b.text for b in blocks]
    assert [b.text for b in blocks] == ["1. Term. Two years.", "2. Fees. Monthly."]


def test_short_one_line_clauses_are_indexed(contract_pdf):
    p = parse_pdf(contract_pdf, ocr=False)
    refs = [c.clause_ref for c in chunk_blocks(p.blocks, p.body_font_size)]
    assert "1.1" in refs and "11.1" in refs


def test_body_sentences_starting_with_section_are_not_headings():
    assert detect_heading("Section 9 shall survive any termination of this Agreement.", 10, 10) is None
    assert detect_heading("Section 2.3 of the Agreement applies to renewals.", 10, 10) is None
    assert detect_heading("SECTION 5. INDEMNITY", 10, 10) == Heading(1, "SECTION 5", "SECTION 5")


def test_section_path_does_not_cross_articles(contract_pdf):
    p = parse_pdf(contract_pdf, ocr=False)
    c121 = next(c for c in chunk_blocks(p.blocks, p.body_font_size) if c.clause_ref == "12.1")
    assert c121.section_path == "12.1 Limitation of Liability"


def test_split_pieces_have_distinct_exact_spans(contract_pdf):
    p = parse_pdf(contract_pdf, ocr=False)
    joined = "\n\n".join(b.text for b in p.blocks)
    parts = [c for c in chunk_blocks(p.blocks, p.body_font_size) if c.clause_ref == "12.1"]
    starts = [c.char_start for c in parts]
    assert starts == sorted(starts) and len(set(starts)) == len(parts)
    for c in parts:
        body = c.text.split("\n\n", 1)[1]
        first, last = split_sentences(body)[0], split_sentences(body)[-1]
        span = joined[c.char_start : c.char_end]
        assert span.startswith(first) and span.endswith(last)


def test_text_offsets_point_into_original_text():
    para = " ".join(f"Clause sentence number {i} sets a duty for party {i}." for i in range(60))
    text = f"1. Duties.\n\n{para}\n\n2. Fees. Customer pays monthly."
    chunks = chunk_blocks(blocks_from_text(text), 0.0)
    for c in chunks:
        body = c.text.split("\n\n", 1)[1] if c.parent_group is not None else c.text
        assert text[c.char_start : c.char_end].endswith(split_sentences(body)[-1])


def test_split_pieces_record_heading_prefix_span():
    head = "8. Governing Law. The laws of Delaware govern this Addendum."
    para = " ".join(f"Sentence {i} sets out dispute step {i} for the parties." for i in range(40))
    text = f"{head}\n\n{para}"
    parts = [c for c in chunk_blocks(blocks_from_text(text), 0.0) if c.clause_ref == "8"]
    assert len(parts) >= 2
    assert all(c.prefix_span == (0, len(head)) for c in parts)
