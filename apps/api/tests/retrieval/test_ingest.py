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

    # All corpora present and non-empty (HR + Phase-4 system-design scenarios/patterns).
    assert counts[settings.chroma_collection_hr_questions] > 0
    assert counts[settings.chroma_collection_company_styles] > 0
    assert counts[settings.chroma_collection_concept_refs] > 0
    assert counts[settings.chroma_collection_design_scenarios] > 0
    assert counts[settings.chroma_collection_design_patterns] > 0
    assert (DEFAULT_CORPORA_DIR / "hr_questions.jsonl").exists()

    # Metadata survived the round-trip (questions carry competency/archetype).
    docs = await store.get(collection=settings.chroma_collection_hr_questions)
    assert all("competency" in d.metadata and "archetype" in d.metadata for d in docs)

    # Design scenarios carry an archetype; grounding patterns carry a dimension.
    scenarios = await store.get(collection=settings.chroma_collection_design_scenarios)
    assert all("archetype" in d.metadata for d in scenarios)
    patterns = await store.get(collection=settings.chroma_collection_design_patterns)
    assert all("dimension" in d.metadata for d in patterns)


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
