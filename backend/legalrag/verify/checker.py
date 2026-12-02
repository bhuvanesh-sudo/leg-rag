"""Check each cited claim against the source text it cites, using the utility model."""

from __future__ import annotations

import json
import re

from rapidfuzz import fuzz

from legalrag.generation.llm import LLM, LLMError
from legalrag.generation.prompts import load_prompt
from legalrag.schemas import Claim

BATCH_SIZE = 8
QUOTE_MATCH = 85
MIN_QUOTE_WORDS = 4
_MODEL_VERDICTS = {"supported", "partially_supported", "unsupported"}
_NEGATIONS = {"not", "no", "neither", "nor", "never", "without", "none"}
_WORD = re.compile(r"[a-z0-9']+")
_DIGITS = re.compile(r"\d+")


def _norm(text: str) -> str:
    return " ".join(text.split())


def _negations(text: str) -> list[str]:
    return sorted(w for w in _WORD.findall(text.lower()) if w in _NEGATIONS)


def match_quote(quote: str, texts: list[str]) -> str | None:
    """Return the contract text the quote matches, or None.

    Fuzzy match (partial_ratio >= 85, per the spec) plus guards against quotes that change the
    meaning: at least 4 words, no longer than the source, the same numbers and the same negation
    words as the matched contract text.
    """
    quote = _norm(quote)
    if len(quote.split()) < MIN_QUOTE_WORDS:
        return None
    for raw in texts:
        text = _norm(raw)
        if len(quote) > len(text):
            continue
        align = fuzz.partial_ratio_alignment(quote, text)
        if align is None or align.score < QUOTE_MATCH:
            continue
        span = text[align.dest_start : align.dest_end]
        if set(_DIGITS.findall(quote)) - set(_DIGITS.findall(span)):
            continue
        if _negations(quote) != _negations(span):
            continue
        return span
    return None


def _ask(
    batch: list[tuple[int, Claim]],
    source_texts: dict[int, str],
    llm: LLM,
    model: str,
    errors: list[str] | None,
):
    cited = sorted({n for _, claim in batch for n in claim.sources})
    sources_block = "\n\n".join(
        f'<source n="{n}">\n{source_texts.get(n, "")}\n</source>' for n in cited
    )
    claims_block = "\n".join(
        f"Claim {cid} (cites {', '.join(f'[{n}]' for n in claim.sources)}): {claim.text}"
        for cid, claim in batch
    )
    messages = [
        {"role": "system", "content": load_prompt("verify")},
        {"role": "user", "content": f"{sources_block}\n\n{claims_block}"},
    ]
    allowed = {cid for cid, _ in batch}
    try:
        raw = llm.complete(messages, model=model, max_tokens=1200, json_mode=True)
        results = json.loads(raw)["results"]
    except LLMError as exc:
        if errors is not None:
            errors.append(exc.code)
        return {}
    except (ValueError, KeyError, TypeError):
        return {}
    out: dict[int, tuple[str, str]] = {}
    for item in results if isinstance(results, list) else []:
        if not isinstance(item, dict):
            continue
        cid, verdict = item.get("id"), item.get("verdict")
        if type(cid) is int and cid in allowed and verdict in _MODEL_VERDICTS:
            out[cid] = (verdict, str(item.get("quote") or ""))
    return out


def verify_claims(
    claims: list[Claim],
    source_texts: dict[int, str],
    llm: LLM,
    model: str,
    errors: list[str] | None = None,
) -> list[Claim]:
    """Check unverified claims. Provider error codes are appended to `errors` when given."""
    pending = [(i, c) for i, c in enumerate(claims) if c.verdict == "unverified"]
    verdicts: dict[int, tuple[str, str]] = {}
    for start in range(0, len(pending), BATCH_SIZE):
        verdicts.update(
            _ask(pending[start : start + BATCH_SIZE], source_texts, llm, model, errors)
        )
    out: list[Claim] = []
    for i, claim in enumerate(claims):
        if i not in verdicts:
            out.append(claim)
            continue
        verdict, quote = verdicts[i]
        evidence = ""
        if verdict in {"supported", "partially_supported"}:
            matched = match_quote(quote, [source_texts.get(n, "") for n in claim.sources])
            if matched is None:
                verdict = "unsupported"
            else:
                evidence = matched
        out.append(claim.model_copy(update={"verdict": verdict, "quote": evidence}))
    return out
