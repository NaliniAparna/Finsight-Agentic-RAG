"""Turn text into vectors.

The model is loaded only when it is first needed, so importing this module is fast
and tests can pass in a small fake embedder instead of downloading a model.
"""

from __future__ import annotations

from typing import Protocol

import numpy as np


class Embedder(Protocol):
    """Anything with an encode(list of texts) -> 2-D numpy array method."""

    name: str

    def encode(self, texts: list[str]) -> np.ndarray: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str, batch_size: int = 32, normalize: bool = True):
        self.name = model_name
        self.batch_size = batch_size
        self.normalize = normalize
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer  # heavy import, done once

            self._model = SentenceTransformer(self.name)
        return self._model

    def encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            raise ValueError("encode() needs at least one text")
        vectors = self._load().encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=self.normalize,
            show_progress_bar=len(texts) > 200,
        )
        vectors = np.asarray(vectors, dtype=np.float32)
        if not np.isfinite(vectors).all():
            raise ValueError("Embedding model returned NaN or infinite values")
        return vectors
