"""Clause-aware chunking: heading detection, section paths and sentence-boundary splitting."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from legalrag.ingest.pdf import TextBlock
from legalrag.schemas import ChunkDraft, PageBoxes
from legalrag.text import split_sentences

PATH_SEP = " › "
MAX_CHARS = 1200
OVERLAP = 150
INLINE_PREFIX_MAX = 200

# A container keyword + number, then end of line or a non-lowercase continuation, so body
# sentences such as "Section 9 shall survive..." or "Section 2.3 of..." are not headings.
_CONTAINER = re.compile(
    r"^(ARTICLE|SECTION|CLAUSE|PART|SCHEDULE|EXHIBIT|ANNEX)\s+([0-9]+|[IVXLC]+)"
    r"(?:[.:\-–—]?\s*$|[.:\-–—]?\s+(?=(?-i:[^a-z])))",
    re.IGNORECASE,
)
_NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+[A-Z]")
_ROMAN = re.compile(r"^([IVXLC]+)\.\s+[A-Z]")
_PARAGRAPH = re.compile(r"(?s)(?:(?!\n[ \t]*\n).)+")


@dataclass
class Heading:
    level: int
    clause_ref: str | None
    title: str
    kind: str = field(default="", compare=False)  # "container" | "numbered" | "roman" | "caps"


def _title(line: str) -> str:
    cut = line.find(". ")
    return (line[:cut] if cut != -1 else line)[:80].rstrip(" .:;")


def detect_heading(text: str, font_size: float, body_font_size: float) -> Heading | None:
    line = text.strip().split("\n", 1)[0].strip()
    if not line:
        return None
    if m := _CONTAINER.match(line):
        return Heading(1, f"{m.group(1)} {m.group(2)}", _title(line), "container")
    if m := _NUMBERED.match(line):
        return Heading(len(m.group(1).split(".")), m.group(1), _title(line), "numbered")
    if m := _ROMAN.match(line):
        return Heading(1, m.group(1), _title(line), "roman")
    ratio = font_size / body_font_size if body_font_size else 1.0
    if line.isupper() and len(line.split()) <= 6 and ratio > 1.08:
        return Heading(1, None, _title(line), "caps")
    return None


@dataclass
class _Unit:
    heading: Heading | None
    heading_block: TextBlock | None
    section_path: str
    body: list[TextBlock] = field(default_factory=list)


@dataclass
class _Sentence:
    text: str
    block: TextBlock
    start: int  # document offset of the first character
    end: int  # document offset just past the last character


def _merge_boxes(blocks: list[TextBlock]) -> list[PageBoxes]:
    by_page: dict[int, list[float]] = {}
    for b in blocks:
        box = by_page.get(b.page)
        if box is None:
            by_page[b.page] = list(b.bbox)
        else:
            box[0], box[1] = min(box[0], b.bbox[0]), min(box[1], b.bbox[1])
            box[2], box[3] = max(box[2], b.bbox[2]), max(box[3], b.bbox[3])
    return [PageBoxes(page=p, bbox=tuple(v)) for p, v in sorted(by_page.items())]


def _draft(
    ord_: int,
    text: str,
    unit: _Unit,
    blocks: list[TextBlock],
    group: int | None,
    span: tuple[int, int] | None = None,
    prefix_span: tuple[int, int] | None = None,
) -> ChunkDraft:
    uniq = list({id(b): b for b in blocks}.values())
    return ChunkDraft(
        ord=ord_,
        text=text,
        section_path=unit.section_path,
        clause_ref=unit.heading.clause_ref if unit.heading else None,
        page_start=min(b.page for b in uniq),
        page_end=max(b.page for b in uniq),
        bboxes=_merge_boxes(uniq),
        parent_group=group,
        char_start=span[0] if span else min(b.char_start for b in uniq),
        char_end=span[1] if span else max(b.char_start + len(b.text) for b in uniq),
        prefix_span=prefix_span,
    )


def _sentences(blocks: list[TextBlock], capacity: int) -> list[_Sentence]:
    out: list[_Sentence] = []
    for block in blocks:
        cursor = 0

        def add(segment: str, block: TextBlock = block) -> None:
            nonlocal cursor
            found = block.text.find(segment, cursor)
            idx = found if found != -1 else cursor
            out.append(_Sentence(segment, block, block.char_start + idx,
                                 block.char_start + idx + len(segment)))
            cursor = idx + len(segment)

        for s in split_sentences(block.text):
            while len(s) > capacity:  # pathological sentence: wrap on whitespace
                cut = s.rfind(" ", 0, capacity)
                cut = cut if cut > 0 else capacity
                add(s[:cut].strip())
                s = s[cut:].strip()
            if s:
                add(s)
    return out


def _join(sentences: list[_Sentence]) -> str:
    parts: list[str] = []
    for i, s in enumerate(sentences):
        if i:
            parts.append(" " if s.block is sentences[i - 1].block else "\n\n")
        parts.append(s.text)
    return "".join(parts)


def _pack(sentences: list[_Sentence], capacity: int, overlap: int) -> list[list[_Sentence]]:
    pieces: list[list[_Sentence]] = []
    current: list[_Sentence] = []
    fresh = 0  # sentences in `current` that are not overlap carried from the previous piece
    for s in sentences:
        if current and len(_join(current + [s])) > capacity:
            pieces.append(current)
            carry: list[_Sentence] = []
            for prev in reversed(current):
                if len(_join([prev] + carry)) > overlap:
                    break
                carry.insert(0, prev)
            while carry and len(_join(carry + [s])) > capacity:
                carry.pop(0)
            current, fresh = carry, 0
        current.append(s)
        fresh += 1
    if current and fresh:
        pieces.append(current)
    return pieces


def _split_unit(unit: _Unit, start_ord: int, max_chars: int, overlap: int) -> list[ChunkDraft]:
    hb = unit.heading_block
    if hb is not None and unit.body and len(hb.text) <= INLINE_PREFIX_MAX:
        prefix, splittable = hb.text, unit.body
    elif hb is not None:
        prefix, splittable = unit.heading.title, [hb, *unit.body]
    else:
        prefix, splittable = "", unit.body
    capacity = max_chars - (len(prefix) + 2 if prefix else 0)
    prefix_span = (hb.char_start, hb.char_start + len(prefix)) if hb is not None else None
    pieces = _pack(_sentences(splittable, capacity), capacity, overlap)
    drafts = []
    for i, piece in enumerate(pieces):
        body = _join(piece)
        text = f"{prefix}\n\n{body}" if prefix else body
        blocks = [s.block for s in piece] + ([hb] if hb is not None else [])
        span = (piece[0].start, piece[-1].end)
        drafts.append(_draft(start_ord + i, text, unit, blocks, start_ord, span, prefix_span))
    return drafts


def chunk_blocks(
    blocks: list[TextBlock],
    body_font_size: float,
    max_chars: int = MAX_CHARS,
    overlap: int = OVERLAP,
) -> list[ChunkDraft]:
    units: list[_Unit] = []
    stack: list[Heading] = []
    current = _Unit(None, None, "")
    for block in blocks:
        heading = detect_heading(block.text, block.font_size, body_font_size)
        if heading is None:
            current.body.append(block)
            continue
        units.append(current)
        if heading.kind == "numbered":
            top = heading.clause_ref.split(".")[0]
            stack = [h for h in stack if not _other_container(h, top)]
        while stack and stack[-1].level >= heading.level:
            stack.pop()
        stack.append(heading)
        current = _Unit(heading, block, PATH_SEP.join(h.title for h in stack))
    units.append(current)

    drafts: list[ChunkDraft] = []
    for unit in units:
        hb = unit.heading_block
        if not unit.body and (hb is None or _is_bare(unit)):
            continue
        parts = ([hb.text] if hb is not None else []) + [b.text for b in unit.body]
        text = "\n\n".join(parts)
        if len(text) <= max_chars:
            drafts.append(_draft(len(drafts), text, unit, ([hb] if hb else []) + unit.body, None))
        else:
            drafts.extend(_split_unit(unit, len(drafts), max_chars, overlap))
    return drafts


def _is_bare(unit: _Unit) -> bool:
    """A heading with no text beyond its title, e.g. "ARTICLE 11 TERM AND TERMINATION"."""
    text = unit.heading_block.text.strip().rstrip(" .:;")
    return unit.heading is not None and text == unit.heading.title


def _other_container(h: Heading, top_number: str) -> bool:
    """True for an ARTICLE/SECTION container numbered differently from clause `top_number`."""
    if h.kind != "container" or h.clause_ref is None:
        return False
    number = h.clause_ref.split()[-1]
    return number.isdigit() and number != top_number


def blocks_from_text(text: str) -> list[TextBlock]:
    """Turn plain text into blocks (one per paragraph) with offsets into the original text."""
    blocks = []
    for m in _PARAGRAPH.finditer(text):
        raw = m.group(0)
        stripped = raw.strip()
        if not stripped:
            continue
        start = m.start() + (len(raw) - len(raw.lstrip()))
        blocks.append(TextBlock(text=stripped, page=1, bbox=(0.0, 0.0, 0.0, 0.0), font_size=0.0, char_start=start))
    return blocks
