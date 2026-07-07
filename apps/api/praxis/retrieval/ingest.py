"""Ingest the retrieval corpora (HR questions, company styles, concept refs) into Chroma.

Idempotent: items upsert by id, so re-running re-embeds and replaces in place. The corpora
live as JSONL under `ml/corpora/`; each line is `{"id", "text", ...metadata}`. Embeddings and
the vector store both arrive as adapters, so a test drives `ingest()` with fakes.

Run with:  python -m praxis.retrieval.ingest
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from praxis.config import settings
from praxis.retrieval.chroma_store import ChromaStore, get_chroma_store
from praxis.retrieval.embeddings import EmbeddingsAdapter, get_embeddings

# apps/api/praxis/retrieval/ingest.py -> repo root is five parents up.
_REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CORPORA_DIR = _REPO_ROOT / "ml" / "corpora"

# Corpus file -> Chroma collection.
CORPUS_FILES: dict[str, str] = {
    "hr_questions.jsonl": settings.chroma_collection_hr_questions,
    "company_styles.jsonl": settings.chroma_collection_company_styles,
    "concept_refs.jsonl": settings.chroma_collection_concept_refs,
    # System-design round (Phase 4): scenarios to pose + grounding refs per design dimension.
    "design_scenarios.jsonl": settings.chroma_collection_design_scenarios,
    "design_patterns.jsonl": settings.chroma_collection_design_patterns,
}


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


async def ingest_file(
    path: Path,
    collection: str,
    store: ChromaStore,
    embeddings: EmbeddingsAdapter,
) -> int:
    """Embed and upsert one JSONL corpus file into `collection`. Returns items ingested."""
    rows = _read_jsonl(path)
    if not rows:
        return 0
    ids = [str(r["id"]) for r in rows]
    documents = [str(r["text"]) for r in rows]
    metadatas = [{k: v for k, v in r.items() if k not in ("id", "text")} for r in rows]
    vectors = await embeddings.embed(documents)
    await store.upsert(
        collection=collection,
        ids=ids,
        documents=documents,
        embeddings=vectors,
        metadatas=metadatas,
    )
    return len(ids)


async def ingest(
    store: ChromaStore,
    embeddings: EmbeddingsAdapter,
    corpora_dir: Path | None = None,
) -> dict[str, int]:
    """Ingest every known corpus file. Returns {collection: count}."""
    base = corpora_dir or DEFAULT_CORPORA_DIR
    counts: dict[str, int] = {}
    for filename, collection in CORPUS_FILES.items():
        path = base / filename
        if path.exists():
            counts[collection] = await ingest_file(path, collection, store, embeddings)
    return counts


async def _main() -> None:
    counts = await ingest(get_chroma_store(), get_embeddings())
    for collection, count in counts.items():
        print(f"ingested {count} items into {collection}")


if __name__ == "__main__":
    asyncio.run(_main())
