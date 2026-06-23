# Praxis API — Agent Context (apps/api)

FastAPI backend: REST (auth/CRUD) + WebSocket, LangGraph orchestrator, retrieval,
scoring, voice adapters. Read the root `CLAUDE.md` first.

## Stack (locked — see docs/02)
- Python 3.11+, FastAPI (async), Uvicorn, Pydantic v2.
- LangGraph + langchain-core for control flow.
- SQLAlchemy 2.0 async + Alembic. PostgreSQL (Neon in prod, local in dev).
- Redis (live session state, pub/sub, rate limit).
- ChromaDB (vectors), sentence-transformers (bge-small), bge-reranker-base.
- Groq `llama-3.3-70b-versatile` (behind an LLM adapter).
- faster-whisper + silero-vad (STT/VAD), Piper (TTS) — behind adapters.
- Auth: Authlib (Google OIDC) + app JWT in httpOnly cookies.

## Package layout (`praxis/`)
- `orchestrator/` — graphs (controller + per-round) + nodes + conditional edges.
- `schemas/` — Pydantic models, including `graph_state.py` (the ONE state model).
- `voice/` — `stt`, `vad`, `tts` adapters behind interfaces + fakes.
- `retrieval/` — Chroma client, chunking/ingestion per corpus, hybrid search, rerank.
- `scoring/` — scorer interface, prompted impl (MVP) + LoRA impl, rubric defs.
- `rounds/` — `coding`, `system_design`, `hr` (round-specific sources/rubrics; coding
  has the sub-graph + sandbox adapter).
- `auth/` — oauth flow, jwt issue/verify, cookie handling, route guard dependency.
- `db/` — SQLAlchemy models, Alembic env, repositories (no raw SQL in nodes/routes).
- `ws/` — WebSocket lifecycle, message protocol, Redis pub/sub bridge.
- `reports/` — synthesis + persistence + serialization.
- `config.py` — typed config; all model names/thresholds/weights here + `.env`.

## Rules specific to the backend
- Routes/nodes depend on adapters and repositories via FastAPI dependency injection,
  never on concrete SDK clients.
- Blocking ML (whisper, embeddings, scorer) runs via `run_in_executor` / a worker, not
  inline in the event loop.
- All DB access through `db/repositories`. No SQL strings scattered in business logic.
- WebSocket handlers are thin: they translate messages to/from orchestrator events and
  Redis; logic lives in `orchestrator/`.
- Every adapter ships with a deterministic fake so tests don't hit providers/network.

## Commands
- Run dev: `uvicorn praxis.main:app --reload`
- Migrate: `alembic revision --autogenerate -m "msg"` then `alembic upgrade head`
- Quality gate: `ruff check . && ruff format --check . && mypy . && pytest`

## Phase 2 scope here (Voice layer)
Phase 0 (auth, DB, upload, app shell) and Phase 1 (ingestion & screening) are **done**.
This phase builds the spoken round-trip **infrastructure only** — NO interview logic, NO
scoring, NO LangGraph round loop (all Phase 3). Build in this order:

1. **Deps + config** — add `faster-whisper`, `silero-vad`, `piper-tts` to deps and append
   the decision-log row in docs/02. Add a Voice section to `config.py`: `stt_model_size`
   ("small"), `stt_device` ("cpu"), `stt_compute_type` ("int8"), `vad_threshold` (0.5),
   `vad_silence_ms` (700), `tts_voice_path`, `audio_sample_rate` (16000), `tts_sample_rate`
   (22050), `bargein_cancel_ms` (150), `latency_target_ms` (1200), `latency_ceiling_ms`
   (2000). No magic numbers outside config.
2. **Voice adapters** — follow the `orchestrator/llm.py` pattern (Protocol + real impl +
   deterministic Fake + `get_*` dep). `voice/stt.py`: `STTAdapter` (streaming partial +
   final) + `FasterWhisperSTT` (executor) + `FakeSTT`. `voice/vad.py`: `VADAdapter`
   (per-frame speech prob + end-of-turn) + `SileroVAD` + `FakeVAD`. `voice/tts.py`:
   `TTSAdapter` (async-generator audio chunks, first-chunk-fast) + `PiperTTS` + `FakeTTS`.
   ElevenLabs left documented-but-unbuilt. Each adapter: blocking ML in executor + a fake.
3. **Protocol schemas** — Pydantic models in `schemas/` for the WS contract (docs/01 §10):
   client→server `audio_chunk`, `control`; server→client `tts_chunk`, `interviewer_text`,
   `state_update`. Plus a `TurnLatency` model (`stt_finalize_ms`, `reasoning_ms`,
   `tts_first_byte_ms`, `total_ms`).
4. **`ws/handlers.py`** — the real loop, handlers stay thin: `audio_chunk` → VAD →
   end-of-turn → STT finalize → placeholder responder (echo + ONE `get_llm()` call) →
   streamed `tts_chunk`. Barge-in cancels in-flight TTS within `bargein_cancel_ms`
   (NFR-4), no double-talk (NFR-7). Wrap each turn in latency instrumentation emitting a
   structured log with the `TurnLatency` breakdown (NFR-21).

Locked decisions: STT/VAD/TTS local & free by default (ElevenLabs/Deepgram are config-flag
swaps only, not built); adapters injected via FastAPI deps so tests use fakes; voice
config in `config.py` + `.env`. Nothing from later phases (no round graph, no rubric
scoring, no Redis state restore yet). New module → test; new adapter → interface + fake.
