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

## Phase 2 — DONE (Voice layer)
Phase 0, Phase 1, and Phase 2 are complete. Phase 2 built the spoken round-trip
infrastructure (no interview logic / scoring / round graph — those are Phase 3), verified
end-to-end live. What exists:

1. **Config + deps** — `faster-whisper`, `silero-vad`, `piper-tts` in `pyproject.toml`
   (decision-log row in docs/02). Voice section in `config.py`: `stt_model_size`,
   `stt_device`, `stt_compute_type`, `vad_threshold`, `vad_silence_ms`, `tts_voice_path`,
   `audio_sample_rate`, `tts_sample_rate`, `bargein_cancel_ms`, `latency_target_ms`,
   `latency_ceiling_ms`. `.env.example` documents them. No magic numbers outside config.
2. **Voice adapters** (Protocol + real impl in an executor + deterministic Fake + `get_*`,
   per the `orchestrator/llm.py` pattern). `voice/stt.py` (`STTAdapter`/`FasterWhisperSTT`/
   `FakeSTT`), `voice/vad.py` (`VADAdapter`/`SileroVAD`/`FakeVAD` — SileroVAD buffers
   arbitrary frames into the silero-required 512-sample windows), `voice/tts.py`
   (`TTSAdapter`/`PiperTTS`/`FakeTTS` — `piper-tts` 1.4.x `synthesize()` →
   `chunk.audio_int16_bytes`). ElevenLabs documented-but-unbuilt.
3. **Protocol schemas** — `schemas/ws.py`: `AudioChunkIn`/`ControlIn` (client→server),
   `TtsChunkOut`/`InterviewerTextOut`/`StateUpdateOut` (server→client), `TurnLatency`.
   Audio is raw `bytes` in Python, base64 on the JSON wire (`AudioBytes`).
4. **`ws/handlers.py`** — `VoiceSession` loop (`audio_chunk` → VAD → end-of-turn → STT →
   placeholder responder = echo + ONE `get_llm()` call → streamed `tts_chunk`); barge-in
   cancels in-flight TTS within `bargein_cancel_ms` (NFR-4), no double-talk (NFR-7);
   per-turn `TurnLatency` logged (NFR-21). Route `/ws/session` in `main.py`. The Groq
   `json_object` path requires the word "json" in the prompt.

Locked decisions (still in force): STT/VAD/TTS local & free by default (ElevenLabs/Deepgram
are config-flag swaps only, not built); adapters injected via FastAPI deps so tests use
fakes; voice config in `config.py` + `.env`. CPU-only runtime here → `STT_MODEL_SIZE=base.en`
in `.env` (model swap is config-only). No Redis state restore yet (Phase 3+).

## Phase 3 — NEXT (HR round end-to-end)
Not started. Replace the placeholder WS responder with the per-round LangGraph loop
(Planner → Ask → Evaluator → Router → Probe), turn-intent handling, hybrid retrieval +
reranker, prompted rubric scoring, and report synthesis. Do not build ahead of it. New
module → test; new adapter → interface + fake.
