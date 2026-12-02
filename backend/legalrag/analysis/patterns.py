"""Keyword patterns that pick candidate clauses for the risk scan.

They are deliberately broad: they only decide which chunks the model looks at. The model decides
whether a candidate is actually a risk for the reader.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from legalrag.schemas import Chunk


def _p(*patterns: str) -> list[re.Pattern]:
    return [re.compile(p, re.IGNORECASE) for p in patterns]


RISK_PATTERNS: dict[str, list[re.Pattern]] = {
    "Non-Compete": _p(
        r"\bnon.?compet",
        r"\bnot\s+(to\s+)?compete\b",
        r"\bcompet(e|ition|itor)\b.{0,60}\b(restrict|prohibit|not.{0,10}engag)",
    ),
    "Non-Solicitation": _p(r"\bnon.?solicit", r"\bsolicit"),
    "Mandatory Arbitration": _p(r"\barbitrat(ion|e|or)\b"),
    "Jury Waiver": _p(r"\bjury\b"),
    "Auto-Renewal": _p(r"\bauto.?renew", r"\bautomatically.{0,40}\brenew"),
    "Termination Without Cause": _p(
        r"\bterminat.{0,30}\bwithout cause\b",
        r"\bterminat.{0,40}\b(for any reason|for convenience|for any or no reason)",
        r"\bat.?will\b",
    ),
    "Liability Cap or Waiver": _p(
        r"\blimitation of liability\b",
        r"\bmaximum liability\b",
        r"\bliabilit\w*\b.{0,80}\blimited to\b",
        r"\bwaive.{0,40}\bliabilit",
        r"\bconsequential damages\b",
    ),
    "Indemnification": _p(r"\bindemnif", r"\bhold\b.{0,20}\bharmless\b"),
    "Exclusivity": _p(r"\bexclusiv(e|ity|ely)\b"),
    "IP Assignment": _p(
        r"\b(assign|transfer).{0,40}\b(intellectual property|IP|invention|work product)\b",
        r"\bwork.?for.?hire\b",
        r"\bhereby assigns?\b",
    ),
    "Unilateral Amendment": _p(
        r"\b(may|can|right to).{0,40}\bamend\b.{0,30}\bat.{0,10}(its|their|our)\b.{0,20}"
        r"(discretion|option|will)\b",
        r"\bmodif.{0,30}\bwithout.{0,30}\bconsent\b",
        r"\breserves? the right to (change|modify|amend)",
    ),
    "Confidentiality": _p(r"\bconfidentialit", r"\bnon.?disclosure\b"),
    "Liquidated Damages or Penalty": _p(
        r"\bliquidated damages\b", r"\bpenalt(y|ies).{0,40}\bbreach\b"
    ),
    "Governing Law and Venue": _p(
        r"\bgoverning law\b",
        r"\bgoverned by\b.{0,40}\blaws?\b",
        r"\b(exclusive )?jurisdiction\b",
        r"\bvenue\b",
    ),
    "Late Fees and Interest": _p(
        r"\blate (fee|charge|payment)",
        r"\binterest\b.{0,40}\b(overdue|late|unpaid)",
    ),
    "Assignment Restriction": _p(r"\bassign\w*\b.{0,60}\b(consent|without)"),
}


@dataclass
class Candidate:
    chunk: Chunk
    types: list[str]


def find_candidates(chunks: list[Chunk]) -> list[Candidate]:
    out: list[Candidate] = []
    for chunk in chunks:
        text = f"{chunk.section_path}\n{chunk.text}" if chunk.section_path else chunk.text
        types = [name for name, pats in RISK_PATTERNS.items() if any(p.search(text) for p in pats)]
        if types:
            out.append(Candidate(chunk, types))
    return out
