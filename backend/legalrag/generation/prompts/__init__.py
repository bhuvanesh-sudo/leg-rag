"""Versioned prompt files. Bump PROMPT_VERSION whenever any prompt text changes."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

PROMPT_VERSION = "2026-12-02.2"
_DIR = Path(__file__).parent


@lru_cache
def load_prompt(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8").strip()
