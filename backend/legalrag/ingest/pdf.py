"""PDF text extraction that keeps page numbers, bounding boxes and font sizes."""

from __future__ import annotations

import shutil
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

import pymupdf

LOW_TEXT_CHARS = 30


class IngestError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class TextBlock:
    text: str
    page: int
    bbox: tuple[float, float, float, float]
    font_size: float
    char_start: int


@dataclass
class ParsedPdf:
    blocks: list[TextBlock]
    num_pages: int
    warnings: list[str] = field(default_factory=list)
    body_font_size: float = 11.0


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def _page_blocks(page_dict: dict) -> list[tuple[str, tuple[float, float, float, float], float, list[float]]]:
    out = []
    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        lines, sizes = [], []
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            lines.append("".join(s["text"] for s in spans))
            sizes.extend(round(s["size"], 1) for s in spans if s["text"].strip())
        text = "\n".join(lines).strip()
        if not text:
            continue
        out.append((text, tuple(block["bbox"]), max(sizes) if sizes else 0.0, sizes))
    return out


def parse_pdf(path: Path, ocr: bool | None = None) -> ParsedPdf:
    use_ocr = ocr_available() if ocr is None else ocr
    try:
        doc = pymupdf.open(path)
    except Exception as exc:  # pymupdf raises several types for unreadable files
        raise IngestError("Could not open this file as a PDF.") from exc
    try:
        if doc.needs_pass:
            raise IngestError("This PDF is password-protected.")
        if not doc.is_pdf:
            raise IngestError("Could not open this file as a PDF.")

        raw: list[tuple[str, tuple[float, float, float, float], float, int]] = []
        all_sizes: list[float] = []
        warnings: list[str] = []
        for page_no, page in enumerate(doc, start=1):
            if len("".join(page.get_text().split())) < LOW_TEXT_CHARS:
                if not use_ocr:
                    warnings.append(
                        f"Page {page_no} has no extractable text and OCR is unavailable; skipped."
                    )
                    continue
                textpage = page.get_textpage_ocr(full=True)
                page_dict = page.get_text("dict", textpage=textpage)
            else:
                page_dict = page.get_text("dict")
            for text, bbox, size, sizes in _page_blocks(page_dict):
                raw.append((text, bbox, size, page_no))
                all_sizes.extend(sizes)
        num_pages = doc.page_count
    finally:
        doc.close()

    if not raw:
        if use_ocr:
            raise IngestError("No extractable text found in this PDF.")
        raise IngestError("No extractable text; install Tesseract to enable OCR.")

    blocks: list[TextBlock] = []
    offset = 0
    for text, bbox, size, page_no in raw:
        blocks.append(TextBlock(text=text, page=page_no, bbox=bbox, font_size=size, char_start=offset))
        offset += len(text) + 2  # blocks are joined with "\n\n"

    return ParsedPdf(
        blocks=blocks,
        num_pages=num_pages,
        warnings=warnings,
        body_font_size=_body_size(all_sizes),
    )


def _body_size(sizes: list[float]) -> float:
    if not sizes:
        return 11.0
    counts = Counter(sizes).most_common()
    if len(counts) > 1 and counts[0][1] == counts[1][1]:
        return float(median(sizes))
    return float(counts[0][0])
