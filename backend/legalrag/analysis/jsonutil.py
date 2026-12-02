"""Tolerant readers for JSON-mode LLM output, which doesn't always keep the types it's asked for."""

from __future__ import annotations


def as_int(value: object) -> int | None:
    """An id or count, accepting the int a schema asks for or the digit string a model sends."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.lstrip("-").isdigit():
            return int(text)
    return None


def as_bool(value: object) -> bool | None:
    """True/False, accepting the bool a schema asks for or "true"/"false" a model sends."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in {"true", "yes"}:
            return True
        if low in {"false", "no"}:
            return False
    return None
