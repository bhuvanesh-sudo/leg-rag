import pytest

from legalrag.ingest.pdf import IngestError, parse_pdf


def test_parse_extracts_blocks_with_pages_boxes_and_offsets(contract_pdf):
    parsed = parse_pdf(contract_pdf, ocr=False)
    assert parsed.num_pages == 3 and parsed.body_font_size == 10
    texts = [b.text for b in parsed.blocks]
    assert "ARTICLE 11 TERM AND TERMINATION" in texts
    b = next(b for b in parsed.blocks if b.text.startswith("11.2"))
    assert b.page == 2 and b.bbox[2] > b.bbox[0] and b.bbox[3] > b.bbox[1]
    joined = "\n\n".join(texts)
    assert all(joined[x.char_start : x.char_start + len(x.text)] == x.text for x in parsed.blocks)


def test_encrypted_pdf_raises(encrypted_pdf):
    with pytest.raises(IngestError, match="This PDF is password-protected."):
        parse_pdf(encrypted_pdf, ocr=False)


def test_blank_pdf_without_ocr_raises(blank_pdf):
    with pytest.raises(IngestError, match="No extractable text; install Tesseract to enable OCR."):
        parse_pdf(blank_pdf, ocr=False)


def test_low_text_page_is_skipped_with_warning(partly_scanned_pdf):
    parsed = parse_pdf(partly_scanned_pdf, ocr=False)
    assert parsed.warnings == ["Page 2 has no extractable text and OCR is unavailable; skipped."]
    assert {b.page for b in parsed.blocks} == {1}


def test_not_a_pdf_raises(tmp_path):
    p = tmp_path / "x.pdf"
    p.write_text("hello")
    with pytest.raises(IngestError, match="Could not open this file as a PDF."):
        parse_pdf(p, ocr=False)
