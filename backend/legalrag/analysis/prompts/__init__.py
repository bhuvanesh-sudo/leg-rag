"""Analysis prompts. Their own version, separate from the answer prompts' PROMPT_VERSION, so
changing them never invalidates saved end-to-end evaluation progress."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

ANALYSIS_PROMPT_VERSION = "2026-12-02.a1"
_DIR = Path(__file__).parent


@lru_cache
def load_analysis_prompt(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8").strip()
