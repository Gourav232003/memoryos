"""Lazy, process-wide loading of the pretrained models.

Each model is loaded once, on first use, behind a lock. Torch inference is serialised per
model because concurrent CPU inference only makes both callers slower.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


@dataclass(frozen=True)
class ModelConfig:
    embedding: str = field(
        default_factory=lambda: os.getenv(
            "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
        )
    )
    reranker: str = field(
        default_factory=lambda: os.getenv("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L6-v2")
    )
    nli: str = field(
        default_factory=lambda: os.getenv("NLI_MODEL", "cross-encoder/nli-deberta-v3-xsmall")
    )
    spacy: str = field(default_factory=lambda: os.getenv("SPACY_MODEL", "en_core_web_sm"))
    device: str = field(default_factory=lambda: os.getenv("ML_DEVICE", "cpu"))


class ModelRegistry:
    def __init__(self, config: ModelConfig | None = None) -> None:
        self.config = config or ModelConfig()
        self._models: dict[str, object] = {}
        self._load_lock = threading.Lock()
        self._locks = {k: threading.Lock() for k in ("embedding", "reranker", "nli")}

    def _get(self, key: str, loader):
        if key not in self._models:
            with self._load_lock:
                if key not in self._models:
                    self._models[key] = loader()
        return self._models[key]

    # -- embeddings -----------------------------------------------------------------
    def embed(self, texts: list[str]) -> np.ndarray:
        """Unit-length embeddings, one row per text."""
        from sentence_transformers import SentenceTransformer

        model = self._get(
            "embedding",
            lambda: SentenceTransformer(self.config.embedding, device=self.config.device),
        )
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        with self._locks["embedding"]:
            out = model.encode(
                texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False
            )
        return np.asarray(out, dtype=np.float32)

    # -- cross-encoders -------------------------------------------------------------
    def rerank(self, query: str, passages: list[str]) -> np.ndarray:
        """Raw relevance logits. Above zero means the model leans towards relevant."""
        from sentence_transformers import CrossEncoder

        model = self._get(
            "reranker",
            lambda: CrossEncoder(self.config.reranker, max_length=512, device=self.config.device),
        )
        if not passages:
            return np.zeros(0, dtype=np.float32)
        import torch

        with self._locks["reranker"]:
            scores = model.predict(
                [(query, p) for p in passages],
                batch_size=16,
                show_progress_bar=False,
                activation_fn=torch.nn.Identity(),
            )
        return np.asarray(scores, dtype=np.float32).reshape(-1)

    def nli(self, pairs: list[tuple[str, str]]) -> np.ndarray:
        """Probabilities, shape (n, 3): contradiction, entailment, neutral."""
        from sentence_transformers import CrossEncoder

        model = self._get(
            "nli", lambda: CrossEncoder(self.config.nli, max_length=512, device=self.config.device)
        )
        if not pairs:
            return np.zeros((0, 3), dtype=np.float32)
        import torch

        with self._locks["nli"]:
            probs = model.predict(
                pairs,
                batch_size=16,
                show_progress_bar=False,
                activation_fn=torch.nn.Softmax(dim=-1),
            )
        labels = {v.lower(): k for k, v in model.model.config.id2label.items()}
        order = [labels["contradiction"], labels["entailment"], labels["neutral"]]
        return np.asarray(probs, dtype=np.float32)[:, order]

    # -- linguistic pipeline --------------------------------------------------------
    def nlp(self):
        import spacy

        return self._get("spacy", lambda: spacy.load(self.config.spacy))

    def warm_up(self) -> None:
        self.embed(["warm up"])
        self.rerank("warm up", ["warm up"])
        self.nli([("warm up", "warm up")])
        self.nlp()("warm up")

    def loaded(self) -> list[str]:
        return sorted(self._models)


@lru_cache(maxsize=1)
def get_models() -> ModelRegistry:
    return ModelRegistry()
