"""Text embedding behind a small protocol so tests can use a fast fake."""

from __future__ import annotations

from functools import lru_cache
from typing import Protocol

import numpy as np

QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    dim: int

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class BgeEmbedder:
    """sentence-transformers embedder for the BGE family (normalised, query prefix)."""

    dim = 384

    def __init__(self, model_name: str, batch_size: int = 64):
        from sentence_transformers import SentenceTransformer  # heavy import, load lazily

        self.model = SentenceTransformer(model_name)
        self.batch_size = batch_size
        self.dim = int(self.model.get_sentence_embedding_dimension())
        self._query = lru_cache(maxsize=512)(self._embed_query_uncached)

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        vecs = self.model.encode(
            texts, batch_size=self.batch_size, normalize_embeddings=True, convert_to_numpy=True
        )
        return vecs.astype(np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self._query(text)

    def _embed_query_uncached(self, text: str) -> np.ndarray:
        vec = self.model.encode([QUERY_PREFIX + text], normalize_embeddings=True, convert_to_numpy=True)
        return vec[0].astype(np.float32)
