"""Split an answer into cited claims and apply the rule checks that need no LLM."""

from __future__ import annotations

import re

from legalrag.schemas import Claim, Verification
from legalrag.text import split_sentences

NOT_FOUND = "Not found in this document."
MIN_WORDS = 4
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_MARKER = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def _markers(sentence: str) -> list[int]:
    seen: list[int] = []
    for group in _MARKER.findall(sentence):
        for n in (int(x) for x in group.split(",")):
            if n not in seen:
                seen.append(n)
    return seen


def _exempt(sentence: str) -> bool:
    words = _MARKER.sub(" ", sentence).split()
    return len(words) < MIN_WORDS


def split_claims(answer: str, n_sources: int) -> list[Claim]:
    if answer.strip() == NOT_FOUND:
        return []
    claims: list[Claim] = []
    offset = 0
    for line in answer.split("\n"):
        line_start = offset
        offset += len(line) + 1
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.endswith(":"):
            continue
        bullet = _BULLET.match(line)
        body_start = bullet.end() if bullet else 0
        body = line[body_start:]
        cursor = 0
        for sentence in split_sentences(body):
            idx = body.find(sentence, cursor)
            idx = idx if idx != -1 else cursor
            cursor = idx + len(sentence)
            if _exempt(sentence):
                continue
            sources = _markers(sentence)
            if not sources:
                verdict = "uncited"
            elif any(n < 1 or n > n_sources for n in sources):
                verdict = "invalid_citation"
            else:
                verdict = "unverified"
            start = line_start + body_start + idx
            claims.append(
                Claim(
                    text=sentence,
                    start=start,
                    end=start + len(sentence),
                    sources=sources,
                    verdict=verdict,
                )
            )
    return claims


def summarize(claims: list[Claim]) -> Verification:
    return Verification(
        claims=claims,
        supported=sum(c.verdict == "supported" for c in claims),
        total=len(claims),
    )
