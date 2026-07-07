"""Retrieval plane tests, driven by the fakes (no Chroma, no models)."""

from __future__ import annotations

import pytest

from praxis.retrieval.chroma_store import FakeChromaStore, _matches
from praxis.retrieval.embeddings import FakeEmbeddings
from praxis.retrieval.hybrid import HybridRetriever
from praxis.retrieval.rerank import FakeReranker
from praxis.schemas.retrieval import RetrievedDoc

COLLECTION = "hr_questions"


async def _seed(store: FakeChromaStore, embeddings: FakeEmbeddings) -> None:
    docs = [
        ("q1", "Tell me about a time you resolved a conflict on your team", "teamwork", "any"),
        ("q2", "Describe a project where you led a difficult delivery", "leadership", "faang"),
        ("q3", "How do you handle disagreement with your manager", "teamwork", "startup"),
        ("q4", "What motivates you in your work", "motivation", "any"),
    ]
    vectors = await embeddings.embed([text for _, text, _, _ in docs])
    await store.upsert(
        collection=COLLECTION,
        ids=[d[0] for d in docs],
        documents=[d[1] for d in docs],
        embeddings=vectors,
        metadatas=[{"competency": d[2], "archetype": d[3]} for d in docs],
    )


def _retriever() -> tuple[HybridRetriever, FakeChromaStore, FakeEmbeddings]:
    store = FakeChromaStore()
    embeddings = FakeEmbeddings()
    retriever = HybridRetriever(store=store, embeddings=embeddings, reranker=FakeReranker())
    return retriever, store, embeddings


async def test_search_returns_relevant_docs() -> None:
    retriever, store, embeddings = _retriever()
    await _seed(store, embeddings)

    results = await retriever.search(collection=COLLECTION, query="conflict with a teammate")

    assert results, "expected at least one hit"
    assert all(isinstance(r, RetrievedDoc) for r in results)
    # The reranker scores by token overlap; the conflict question should top the list.
    assert results[0].id == "q1"


async def test_where_filter_scopes_corpus() -> None:
    retriever, store, embeddings = _retriever()
    await _seed(store, embeddings)

    results = await retriever.search(
        collection=COLLECTION,
        query="leadership and delivery",
        where={"archetype": {"$in": ["faang", "any"]}},
    )

    ids = {r.id for r in results}
    assert "q3" not in ids  # q3 is startup-only
    assert "q2" in ids


async def test_exclude_ids_prevents_repetition() -> None:
    retriever, store, embeddings = _retriever()
    await _seed(store, embeddings)

    results = await retriever.search(
        collection=COLLECTION, query="teamwork conflict", exclude_ids={"q1"}
    )

    assert all(r.id != "q1" for r in results)


async def test_empty_collection_returns_empty() -> None:
    retriever, _store, _embeddings = _retriever()
    assert await retriever.search(collection="missing", query="anything") == []


@pytest.mark.parametrize(
    ("meta", "where", "expected"),
    [
        ({"a": "x"}, None, True),
        ({"a": "x"}, {"a": "x"}, True),
        ({"a": "x"}, {"a": "y"}, False),
        ({"a": "x"}, {"a": {"$in": ["x", "y"]}}, True),
        ({"a": "x"}, {"a": {"$ne": "x"}}, False),
        ({"a": "x", "b": 1}, {"$and": [{"a": "x"}, {"b": 1}]}, True),
    ],
)
def test_where_matcher(meta: dict[str, object], where: dict | None, expected: bool) -> None:
    assert _matches(meta, where) is expected


async def test_rerank_disabled_falls_back_to_fused(monkeypatch: pytest.MonkeyPatch) -> None:
    from praxis.config import settings

    monkeypatch.setattr(settings, "rerank_enabled", False)
    retriever, store, embeddings = _retriever()
    await _seed(store, embeddings)

    results = await retriever.search(collection=COLLECTION, query="motivation", top_n=2)
    assert len(results) <= 2
