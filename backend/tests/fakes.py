"""Deterministic stand-ins for the embedding and reranking models."""

from __future__ import annotations

import json
import re
import zlib

import numpy as np

_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class HashEmbedder:
    dim = 384

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for tok in _tokens(text):
            v[zlib.crc32(tok.encode()) % self.dim] += 1.0
        norm = np.linalg.norm(v)
        if norm == 0:
            v[0] = 1.0
            return v
        return v / norm

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim), np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text)


class OverlapReranker:
    """Scores a text by how many distinct query words it shares."""

    def score(self, query: str, texts: list[str]) -> list[float]:
        q = set(_tokens(query))
        return [float(len(q & set(_tokens(t)))) for t in texts]


class FakeLLM:
    """Scripted LLM: `responder(messages, model)` returns the reply text."""

    def __init__(self, responder, fail_with=None):
        self.responder = responder
        self.fail_with = fail_with
        self.calls: list[tuple[str, list[dict], bool]] = []

    def complete(self, messages, *, model, max_tokens, json_mode=False, temperature=0.0):
        self.calls.append((model, messages, json_mode))
        if self.fail_with:
            raise self.fail_with
        return self.responder(messages, model)

    def stream(self, messages, *, model, max_tokens, temperature=0.1):
        self.calls.append((model, messages, False))
        if self.fail_with:
            raise self.fail_with
        text = self.responder(messages, model)
        for i in range(0, len(text), 3):
            yield text[i : i + 3]


def scripted(
    answer="Either party may terminate for any reason [1].",
    verdict="supported",
    quote="Either party may terminate this Agreement for any reason",
):
    def respond(messages, model):
        system = messages[0]["content"]
        if "standalone question" in system:
            return "Can Northwind terminate for convenience?"
        if '"results"' in system:
            return json.dumps({"results": [{"id": 0, "verdict": verdict, "quote": quote}]})
        return answer

    return respond
