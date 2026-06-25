# Praxis — Agent Context (root)

Voice-native adaptive technical interview engine. This file is read automatically by
Claude Code. Keep it accurate; it is the main defense against drift.

## Read first
- Full system flow & data: `docs/01-system-architecture.md`
- LOCKED stack: `docs/02-technical-requirements.md`
- Build order: `docs/03-build-plan.md`
- Requirements & latency targets: `docs/04-functional-nonfunctional-requirements.md`

## Current phase
> **Phase 3 — HR round end-to-end (NOT STARTED).** Do not build ahead of this phase.
> (Update this line every time you start a new phase.)
>
> Phase 0, Phase 1, and **Phase 2 (Voice layer) are complete** — summaries below. Phase 3
> replaces the Phase-2 placeholder WS responder with the real per-round LangGraph loop
> (Planner → Ask → Evaluator → Router → Probe), turn-intent handling, hybrid retrieval +
> reranker, prompted rubric scoring, and report synthesis (docs/03). Nothing in Phase 3 is
> built yet.
>
> **Phase 2 — DONE.** Spoken round-trip infrastructure, verified end-to-end live (mic →
> VAD → STT → Groq → Piper → playback, with barge-in + latency logging):
> - `voice/stt.py` — `STTAdapter` + `FasterWhisperSTT` (executor) + `FakeSTT`.
> - `voice/vad.py` — `VADAdapter` + `SileroVAD` + `FakeVAD`; end-of-turn (silence window)
>   and barge-in. SileroVAD buffers arbitrary frames into 512-sample windows (silero req).
> - `voice/tts.py` — `TTSAdapter` + `PiperTTS` (streaming, `piper-tts` 1.4.x
>   `synthesize()`→`audio_int16_bytes`) + `FakeTTS`; ElevenLabs swap documented-only.
> - `schemas/ws.py` — WS protocol models (`audio_chunk`/`control`/`tts_chunk`/
>   `interviewer_text`/`state_update`) + `TurnLatency`; audio is base64 on the wire.
> - `ws/handlers.py` — `VoiceSession` turn loop + barge-in cancel (`bargein_cancel_ms`) +
>   per-turn latency logging (NFR-21); placeholder responder = echo + ONE Groq call. Route
>   `/ws/session` registered in `main.py`.
> - Web: `/voice-test` screen + `lib/voiceClient.ts` (mic capture, WS, playback,
>   client-side barge-in) + `lib/audio.ts` + `lib/wsMessages.ts`.
>
> Phase 2 decisions (locked, still in force): STT/VAD/TTS are **local & free** by default
> (faster-whisper / silero-vad / Piper) — ElevenLabs & Deepgram stay config-flag adapter
> swaps only, NOT built (NFR-19). Deps `faster-whisper`, `silero-vad`, `piper-tts` recorded
> in docs/02. Latency targets enforced (NFR-1: ≤1.2 s, ceiling 2 s), instrumented per turn.
> Voice config in `config.py` + `.env` (no magic numbers). Runtime is CPU-only here, so STT
> uses `base.en` (config `STT_MODEL_SIZE`), not the `small` default; model swap is
> config-only. The Groq `json_object` path requires the word "json" in the prompt.
>
> **Phase 1 — DONE.** Inputs become structured, persisted, visible state:
> - Adapters: `orchestrator/llm.py` (`LLMAdapter`/`GroqLLM`/`FakeLLM`),
>   `retrieval/embeddings.py` (`EmbeddingsAdapter`/`BgeEmbeddings`/`FakeEmbeddings`).
> - `ingestion/` extract (pdfplumber/docx2txt via storage adapter) + parse (LLM JSON →
>   `ResumeParsed`/`JDParsed`, persisted to `parsed_json`) + competency map.
> - `screening/` fit (`w_dense·cosine + w_coverage·LLM-coverage`) + company archetype
>   resolution. `POST /screening` pipeline + `GET /sessions/{id}`.
> - Web: `POST /screening` after upload; result (fit + band + archetype + top
>   competencies + rationale) on session detail; fit score in dashboard list.
> - 3 company archetypes seeded (`python -m praxis.db.seeds.company_profiles`).
>
> Phase 1 decisions (locked, still in force): competency map persists in
> `interview_sessions.config_json` (no schema change); screening runs via an explicit
> `POST /screening {resume_id, jd_id}`; deps added — pdfplumber, docx2txt, groq,
> sentence-transformers (all recorded in docs/02). Storage adapter gained `read(url)`.

## Non-negotiables (do not violate)
- The stack is LOCKED in docs/02. Never add a library outside it without recording a
  decision in that file's decision log first.
- LangGraph owns ALL control flow. No imperative round-sequencing anywhere.
- Every external provider (STT, TTS, LLM, embeddings, reranker, sandbox) is called
  through an adapter/interface. Nodes and routes NEVER import a provider SDK directly.
- The LangGraph state is ONE Pydantic model (`apps/api/praxis/schemas/graph_state.py`).
  No loose dicts passed between nodes.
- Rubric SCORES come from the scoring module, not the LLM. The LLM only does
  qualitative critique + the probe/branch decision.
- Async end-to-end. Blocking ML calls run in a thread/process pool.
- No browser storage for app data. Server is the source of truth; the SPA caches via
  React Query.
- Config (model names, thresholds, rubric weights, time budgets) lives in a typed
  config module + `.env`. No magic numbers in code.

## Definition of done (every task)
- Python: `ruff check`, `ruff format`, `mypy` all clean; `pytest` passing.
- TS: `tsc --noEmit`, ESLint, Prettier clean; Vitest passing.
- New module → has a test. New adapter → has an interface + a fake for tests.

## When unsure — ASK before:
- adding a dependency, changing the graph topology, or altering the DB schema.
Prefer the smallest change that satisfies the current phase task.

## Repo map
- `apps/api` — FastAPI backend (has its own CLAUDE.md)
- `apps/web` — React + Vite + TS frontend (has its own CLAUDE.md)
- `ml/` — LoRA training + RAG corpora sources + ingestion (outside the serving path)
- `infra/` — Dockerfiles, seed scripts
- `docker-compose.yml` — dev stack (root)
