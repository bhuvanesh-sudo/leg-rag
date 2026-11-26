"""Sentence splitting tuned for contract prose."""

from __future__ import annotations

import re

ABBREVIATIONS = {
    "sec.", "no.", "e.g.", "i.e.", "inc.", "ltd.", "co.", "u.s.", "mr.", "ms.", "dr.",
    "vs.", "cf.", "art.", "para.",
}
_BOUNDARY = re.compile(r"(?<=[.;?!])\s+(?=[A-Z0-9(\"“'‘])")
_BARE_NUMBER = re.compile(r"^\d+\.$")


def split_sentences(text: str) -> list[str]:
    """Split text into sentences, keeping trailing punctuation."""
    sentences: list[str] = []
    start = 0
    for m in _BOUNDARY.finditer(text):
        before = text[start : m.start()]
        words = before.split()
        last = words[-1].lower() if words else ""
        if last in ABBREVIATIONS:
            continue
        if _BARE_NUMBER.match(last) and text[m.end() : m.end() + 1].isdigit():
            continue
        piece = before.strip()
        if piece:
            sentences.append(piece)
        start = m.end()
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences
