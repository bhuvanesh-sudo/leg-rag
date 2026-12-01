"""Rewrite a follow-up message into a standalone question for retrieval."""

from __future__ import annotations

from legalrag.generation.llm import LLM, LLMError
from legalrag.generation.prompts import load_prompt


def rewrite_question(question: str, history: list[dict], llm: LLM, model: str) -> str:
    if not history:
        return question
    convo = "\n".join(f"{h['role'].capitalize()}: {h['content']}" for h in history)
    messages = [
        {"role": "system", "content": load_prompt("rewrite")},
        {"role": "user", "content": f"Conversation:\n{convo}\n\nFollow-up: {question}"},
    ]
    try:
        reply = llm.complete(messages, model=model, max_tokens=120)
    except LLMError:
        return question
    reply = reply.strip().strip('"“”\'').strip()
    return reply or question
