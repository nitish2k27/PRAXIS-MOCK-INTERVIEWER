"""Hybrid retrieval: dense (bge + Chroma) ⊕ sparse (BM25) fused via Reciprocal Rank Fusion,
then cross-encoder reranked.

This is the single retrieval entry point for the orchestrator (question selection, grounding).
It owns no provider SDK — embeddings, the vector store, and the reranker all arrive as
adapters. Anti-repetition is a post-fusion id exclusion; metadata filters pass straight to the
store's `where`. RRF is rank-based, so dense and sparse scales never need normalizing.
"""

from __future__ import annotations

import re
from typing import Any

from rank_bm25 import BM25Okapi

from praxis.config import settings
from praxis.retrieval.chroma_store import ChromaStore, get_chroma_store
from praxis.retrieval.embeddings import EmbeddingsAdapter, get_embeddings
from praxis.retrieval.rerank import RerankAdapter, get_reranker
from praxis.schemas.retrieval import RetrievedDoc

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class HybridRetriever:
    def __init__(
        self,
        *,
        store: ChromaStore,
        embeddings: EmbeddingsAdapter,
        reranker: RerankAdapter,
    ) -> None:
        self._store = store
        self._embeddings = embeddings
        self._reranker = reranker

    async def search(
        self,
        *,
        collection: str,
        query: str,
        where: dict[str, Any] | None = None,
        exclude_ids: set[str] | None = None,
        top_n: int | None = None,
    ) -> list[RetrievedDoc]:
        top_n = top_n or settings.retrieval_n_rerank

        [qvec] = await self._embeddings.embed([query])
        dense = await self._store.query(
            collection=collection, embedding=qvec, n=settings.retrieval_n_dense, where=where
        )
        corpus = await self._store.get(collection=collection, where=where)
        sparse = self._bm25(query, corpus, n=settings.retrieval_n_sparse)

        fused = self._rrf(dense, sparse)
        if exclude_ids:
            fused = [d for d in fused if d.id not in exclude_ids]
        if not fused:
            return []
        if settings.rerank_enabled:
            return await self._reranker.rerank(query=query, docs=fused, top_n=top_n)
        return fused[:top_n]

    def _bm25(self, query: str, corpus: list[RetrievedDoc], n: int) -> list[RetrievedDoc]:
        if not corpus:
            return []
        tokenized = [_tokenize(d.text) for d in corpus]
        bm25 = BM25Okapi(tokenized)
        scores = bm25.get_scores(_tokenize(query))
        ranked = sorted(
            (d.model_copy(update={"score": float(s)}) for d, s in zip(corpus, scores, strict=True)),
            key=lambda d: d.score,
            reverse=True,
        )
        return ranked[:n]

    def _rrf(self, dense: list[RetrievedDoc], sparse: list[RetrievedDoc]) -> list[RetrievedDoc]:
        k = settings.hybrid_rrf_k
        fused: dict[str, float] = {}
        by_id: dict[str, RetrievedDoc] = {}
        for ranked in (dense, sparse):
            for rank, doc in enumerate(ranked):
                fused[doc.id] = fused.get(doc.id, 0.0) + 1.0 / (k + rank + 1)
                by_id.setdefault(doc.id, doc)
        return [
            by_id[id_].model_copy(update={"score": score})
            for id_, score in sorted(fused.items(), key=lambda kv: kv[1], reverse=True)
        ]


def get_retriever() -> HybridRetriever:
    """FastAPI dependency. Tests override via `app.dependency_overrides`."""
    return HybridRetriever(
        store=get_chroma_store(), embeddings=get_embeddings(), reranker=get_reranker()
    )
