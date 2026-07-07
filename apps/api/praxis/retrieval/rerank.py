"""Cross-encoder reranker adapter. Retrieval depends on `RerankAdapter`, never on the model.

`BgeReranker` wraps a `sentence-transformers` CrossEncoder (`BAAI/bge-reranker-base`); its
blocking `predict` runs in an executor. `FakeReranker` scores by query/doc token overlap so
tests can assert reordering without loading a model. The hybrid retriever honors
`settings.rerank_enabled`, so disabling the reranker (e.g. on a slow CPU box) is config-only.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, Protocol

from praxis.config import settings
from praxis.schemas.retrieval import RetrievedDoc

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall(text.lower()))


class RerankAdapter(Protocol):
    async def rerank(
        self, *, query: str, docs: list[RetrievedDoc], top_n: int
    ) -> list[RetrievedDoc]:
        """Reorder `docs` by relevance to `query`, returning the top `top_n` with new scores."""
        ...


class BgeReranker:
    """`BAAI/bge-reranker-base` cross-encoder, loaded lazily and run off-loop."""

    def __init__(self, *, model_name: str | None = None) -> None:
        self._model_name = model_name or settings.reranker_model
        self._model: Any | None = None

    def _load(self) -> Any:
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self._model_name)
        return self._model

    async def rerank(
        self, *, query: str, docs: list[RetrievedDoc], top_n: int
    ) -> list[RetrievedDoc]:
        if not docs:
            return []
        loop = asyncio.get_running_loop()
        scores = await loop.run_in_executor(None, self._predict, query, [d.text for d in docs])
        ranked = sorted(
            (d.model_copy(update={"score": float(s)}) for d, s in zip(docs, scores, strict=True)),
            key=lambda d: d.score,
            reverse=True,
        )
        return ranked[:top_n]

    def _predict(self, query: str, texts: list[str]) -> list[float]:
        model = self._load()
        return list(model.predict([(query, t) for t in texts]))


class FakeReranker:
    """Deterministic reranker: scores by token overlap with the query (ties broken by id)."""

    async def rerank(
        self, *, query: str, docs: list[RetrievedDoc], top_n: int
    ) -> list[RetrievedDoc]:
        q = _tokens(query)
        ranked = sorted(
            (d.model_copy(update={"score": float(len(q & _tokens(d.text)))}) for d in docs),
            key=lambda d: (d.score, d.id),
            reverse=True,
        )
        return ranked[:top_n]


_reranker: RerankAdapter | None = None


def get_reranker() -> RerankAdapter:
    """FastAPI dependency. Tests override via `app.dependency_overrides`."""
    global _reranker
    if _reranker is None:
        _reranker = BgeReranker()
    return _reranker
