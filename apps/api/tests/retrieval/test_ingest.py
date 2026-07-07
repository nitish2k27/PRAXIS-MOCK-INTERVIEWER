"""Ingestion smoke test: the real corpora files load into a fake store and are queryable."""

from __future__ import annotations

from praxis.config import settings
from praxis.retrieval.chroma_store import FakeChromaStore
from praxis.retrieval.embeddings import FakeEmbeddings
from praxis.retrieval.ingest import DEFAULT_CORPORA_DIR, ingest


async def test_ingests_real_corpora_into_collections() -> None:
    store = FakeChromaStore()
    embeddings = FakeEmbeddings()

    counts = await ingest(store, embeddings)

    # All three corpora present and non-empty.
    assert counts[settings.chroma_collection_hr_questions] > 0
    assert counts[settings.chroma_collection_company_styles] > 0
    assert counts[settings.chroma_collection_concept_refs] > 0
    assert (DEFAULT_CORPORA_DIR / "hr_questions.jsonl").exists()

    # Metadata survived the round-trip (questions carry competency/archetype).
    docs = await store.get(collection=settings.chroma_collection_hr_questions)
    assert all("competency" in d.metadata and "archetype" in d.metadata for d in docs)


async def test_ingest_is_idempotent() -> None:
    store = FakeChromaStore()
    embeddings = FakeEmbeddings()

    first = await ingest(store, embeddings)
    again = await ingest(store, embeddings)

    assert first == again
    assert (
        await store.count(settings.chroma_collection_hr_questions)
        == first[settings.chroma_collection_hr_questions]
    )
