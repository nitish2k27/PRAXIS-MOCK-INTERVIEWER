"""Chroma vector store adapter. Retrieval depends on `ChromaStore`, never on chromadb directly.

`ChromaDBStore` wraps a persistent local Chroma client; embeddings are always supplied by
the caller (the `EmbeddingsAdapter`), so Chroma never runs its own embedding function and the
store stays embedding-agnostic. All client calls are blocking, so they run in an executor.
`FakeChromaStore` is a deterministic in-memory implementation for tests (no disk, no model).

`where` filters use the Chroma operator subset both back-ends honor: flat equality
(`{"k": "v"}`), `{"k": {"$eq": v}}`, `{"k": {"$in": [...]}}`, `{"k": {"$ne": v}}`, and a
top-level `{"$and": [...]}`.
"""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

from praxis.config import settings
from praxis.retrieval.embeddings import cosine
from praxis.schemas.retrieval import RetrievedDoc


class ChromaStore(Protocol):
    async def upsert(
        self,
        *,
        collection: str,
        ids: list[str],
        documents: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict[str, Any]],
    ) -> None:
        """Insert or replace items in `collection`."""
        ...

    async def query(
        self,
        *,
        collection: str,
        embedding: list[float],
        n: int,
        where: dict[str, Any] | None = None,
    ) -> list[RetrievedDoc]:
        """Return the `n` nearest items to `embedding`, most-relevant first."""
        ...

    async def get(
        self, *, collection: str, where: dict[str, Any] | None = None
    ) -> list[RetrievedDoc]:
        """Return all items (optionally filtered). Used to build the BM25 index."""
        ...

    async def count(self, collection: str) -> int:
        """Number of items in `collection` (0 if it does not exist)."""
        ...


def _matches(metadata: dict[str, Any], where: dict[str, Any] | None) -> bool:
    """Evaluate the supported `where` operator subset against one item's metadata."""
    if not where:
        return True
    for key, cond in where.items():
        if key == "$and":
            if not all(_matches(metadata, sub) for sub in cond):
                return False
            continue
        value = metadata.get(key)
        if isinstance(cond, dict):
            for op, operand in cond.items():
                if op == "$eq" and value != operand:
                    return False
                if op == "$ne" and value == operand:
                    return False
                if op == "$in" and value not in operand:
                    return False
        elif value != cond:
            return False
    return True


class ChromaDBStore:
    """Persistent local Chroma. Lazily creates the client; offloads blocking calls."""

    def __init__(self, *, persist_dir: str | None = None) -> None:
        self._persist_dir = persist_dir or settings.chroma_persist_dir
        self._client: Any | None = None

    def _collection(self, name: str) -> Any:
        if self._client is None:
            import chromadb

            self._client = chromadb.PersistentClient(path=self._persist_dir)
        # embedding_function=None: we always pass vectors explicitly.
        return self._client.get_or_create_collection(name=name, embedding_function=None)

    async def upsert(
        self,
        *,
        collection: str,
        ids: list[str],
        documents: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict[str, Any]],
    ) -> None:
        if not ids:
            return
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: self._collection(collection).upsert(
                ids=ids, documents=documents, embeddings=embeddings, metadatas=metadatas
            ),
        )

    async def query(
        self,
        *,
        collection: str,
        embedding: list[float],
        n: int,
        where: dict[str, Any] | None = None,
    ) -> list[RetrievedDoc]:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: self._collection(collection).query(
                query_embeddings=[embedding],
                n_results=n,
                where=where or None,
                include=["documents", "metadatas", "distances"],
            ),
        )
        ids = (result.get("ids") or [[]])[0]
        docs = (result.get("documents") or [[]])[0]
        metas = (result.get("metadatas") or [[]])[0]
        dists = (result.get("distances") or [[]])[0]
        out: list[RetrievedDoc] = []
        for id_, text, meta, dist in zip(ids, docs, metas, dists, strict=False):
            # Chroma returns a distance (lower = closer); expose it as a similarity score.
            out.append(
                RetrievedDoc(
                    id=id_, text=text or "", metadata=dict(meta or {}), score=1.0 / (1.0 + dist)
                )
            )
        return out

    async def get(
        self, *, collection: str, where: dict[str, Any] | None = None
    ) -> list[RetrievedDoc]:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: self._collection(collection).get(
                where=where or None, include=["documents", "metadatas"]
            ),
        )
        ids = result.get("ids") or []
        docs = result.get("documents") or []
        metas = result.get("metadatas") or []
        return [
            RetrievedDoc(id=id_, text=text or "", metadata=dict(meta or {}))
            for id_, text, meta in zip(ids, docs, metas, strict=False)
        ]

    async def count(self, collection: str) -> int:
        loop = asyncio.get_running_loop()
        return int(await loop.run_in_executor(None, lambda: self._collection(collection).count()))


class FakeChromaStore:
    """Deterministic in-memory store for tests. Cosine-ranks against supplied embeddings."""

    def __init__(self) -> None:
        # collection -> id -> (text, embedding, metadata)
        self._data: dict[str, dict[str, tuple[str, list[float], dict[str, Any]]]] = {}

    async def upsert(
        self,
        *,
        collection: str,
        ids: list[str],
        documents: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict[str, Any]],
    ) -> None:
        store = self._data.setdefault(collection, {})
        for id_, text, emb, meta in zip(ids, documents, embeddings, metadatas, strict=True):
            store[id_] = (text, emb, dict(meta))

    async def query(
        self,
        *,
        collection: str,
        embedding: list[float],
        n: int,
        where: dict[str, Any] | None = None,
    ) -> list[RetrievedDoc]:
        items = self._data.get(collection, {})
        scored = [
            RetrievedDoc(id=id_, text=text, metadata=meta, score=cosine(embedding, emb))
            for id_, (text, emb, meta) in items.items()
            if _matches(meta, where)
        ]
        scored.sort(key=lambda d: d.score, reverse=True)
        return scored[:n]

    async def get(
        self, *, collection: str, where: dict[str, Any] | None = None
    ) -> list[RetrievedDoc]:
        items = self._data.get(collection, {})
        return [
            RetrievedDoc(id=id_, text=text, metadata=meta)
            for id_, (text, _emb, meta) in items.items()
            if _matches(meta, where)
        ]

    async def count(self, collection: str) -> int:
        return len(self._data.get(collection, {}))


_store: ChromaStore | None = None


def get_chroma_store() -> ChromaStore:
    """FastAPI dependency. Tests override via `app.dependency_overrides`."""
    global _store
    if _store is None:
        _store = ChromaDBStore()
    return _store
