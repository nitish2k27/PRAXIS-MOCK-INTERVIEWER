"""Retrieval result model shared by the Chroma store, reranker, and hybrid retriever."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RetrievedDoc(BaseModel):
    """One retrieved corpus item. `score` is relevance — higher is better — after whatever
    stage produced it (dense distance→similarity, RRF fusion, or rerank)."""

    id: str
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    score: float = 0.0
