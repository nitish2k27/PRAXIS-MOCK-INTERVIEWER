# Praxis — Agent Context (root)

Voice-native adaptive technical interview engine. This file is read automatically by
Claude Code. Keep it accurate; it is the main defense against drift.

## Read first
- Full system flow & data: `docs/01-system-architecture.md`
- LOCKED stack: `docs/02-technical-requirements.md`
- Build order: `docs/03-build-plan.md`
- Requirements & latency targets: `docs/04-functional-nonfunctional-requirements.md`

## Current phase
> **Phase 5 — Coding round + sandbox (NOT STARTED).** Do not build ahead of this phase.
> (Update this line every time you start a new phase.)
>
> Phase 0–4 are complete — summaries below. Phase 5 adds the coding round: a `RoundConfig`
> reusing the Phase-4 controller, a Monaco coding panel wired over WS, and a sandbox adapter
> (behind an interface + fake) that runs candidate code against tests, feeding the scorer.
> `coding` then joins `settings.enabled_rounds` and slots first in the canonical round order.
> Nothing in Phase 5 is built yet.
>
> **Phase 4 — DONE.** `screening → system-design → HR` runs as one gated multi-round voice
> session producing one cross-round report. Built by **extending the single `StateGraph`** (still
> ONE compiled graph, ONE `MemorySaver` keyed by `session_id`, ONE `GraphState`) — no nested
> subgraphs; all sequencing/gating/early-exit is conditional edges:
> - `config.py` — `round_order` (canonical `["coding","system_design","hr"]`), `enabled_rounds`
>   (`["system_design","hr"]`), `round_gate_threshold` (0.4), design-corpus collection names.
> - `schemas/state.py` — the ONE `GraphState` gained the multi-round fields (`round_plan`,
>   `current_round_index`, `round_type` now controller-set, `round_weights`,
>   `screening_competencies`, `scenario`, `round_results: list[RoundResult]`,
>   `pending_round_transition`, `session_complete`); `round_complete`/`round_score`/`report` stay
>   as back-compat reads.
> - `orchestrator/nodes.py` — per-round nodes (`intent/clarify/evaluate/plan/probe`) are reused
>   verbatim, made round-agnostic by resolving `self._rounds[state.round_type]`; new controller
>   nodes `controller_setup` (builds the round plan = order ∩ profile rounds ∩ enabled), the
>   config-gated scenario branch in `plan`, `round_summary` (snapshots a `RoundResult` + resets
>   the per-round scratchpad), `advance_round`, `final_report` (cross-round synthesis). Gates:
>   `intent_router`/`route_after_eval` terminal → `round_summary`; new `route_after_round`
>   advances iff `round_score ≥ round_gate_threshold` AND a next round exists, else early-exits.
> - `rounds/` — `RoundConfig` extended (`round_label`, `competency_mode`, `fixed_competencies`,
>   `uses_scenario`, `scenario_collection`/`scenario_system`, `round_intro`); `system_design.py`
>   is the scenario-anchored round (5 rubric dimensions as fixed competencies); `rounds/__init__.py`
>   is the `ROUND_CONFIGS` registry.
> - `scoring/rubrics.py` — `SYSTEM_DESIGN_RUBRIC`. `ml/corpora/` — `design_scenarios.jsonl` +
>   `design_patterns.jsonl`, both added to `retrieval/ingest.py` (still idempotent).
> - `reports/` — `synthesize.py` is now cross-round (`ReportData.rounds` + `overall_score`/
>   `overall_band`); `persist.py` `persist_completed_session` writes N rounds + turns + ONE report
>   (no schema change — per-round breakdown rides in the report's JSON column). `GET
>   /sessions/{id}/report` returns the multi-round shape.
> - `ws/handlers.py` — emits `round_transition` before a new round's opening question; persistence
>   + completion switch from `round_complete` to `session_complete`.
> - Web — `Interview.tsx` gained the "Round X of N" bar + transition/complete banners driven off
>   `round_transition`/`session_complete`; new `components/RoundSection.tsx` + multi-round
>   `ReportView.tsx`; `lib/api.ts` `Report` gained `rounds[]`.
>
> Phase 4 decisions (locked, still in force): **no new deps, no DB schema change / migration**
> (rounds/turns/reports tables + `company_profiles.round_mix_json` already existed); one unified
> controller graph, NOT nested subgraphs (keeps the turn-processor + checkpointer model); round
> order is canonical (config) not weight-ranked; `round_mix_json` weights are reused as cross-round
> report aggregation weights (renormalized over rounds that ran); system-design "competencies" ARE
> the rubric dimensions (deliberate engine reuse). Latency compounds across rounds but is no worse
> per turn than Phase 3 (still missed on the CPU-only box; real fix is Phase 6). Full plan:
> `docs/06-phase4-plan.md`.
>
> **Phase 3 — DONE.** A full HR round runs over voice, scored, with a persisted report:
> - `retrieval/` — `ChromaStore` (chroma_store.py) + `RerankAdapter`/`BgeReranker`
>   (rerank.py) + `HybridRetriever` (hybrid.py: dense⊕BM25 via RRF → rerank, metadata
>   filters + anti-repetition), each with a fake. `retrieval/ingest.py` CLI loads
>   `ml/corpora/*.jsonl` (HR questions, company styles, concept refs) into Chroma.
> - `scoring/` — `Rubric`/`HR_RUBRIC` (rubrics.py; aggregation lives here) + `ScorerAdapter`/
>   `PromptedScorer`/`FakeScorer` (scorer.py). Scores come from the scorer, NEVER the
>   interviewer node; `lora_client.py` stays a Phase-6 stub behind the same interface.
> - `schemas/state.py` — the ONE `GraphState`. `orchestrator/nodes.py` (intent, clarify,
>   evaluate, plan, probe, report + the conditional-edge gates) + `orchestrator/graph.py`
>   (`build_interview_graph` + `MemorySaver` + `InterviewEngine.process_turn`).
>   `rounds/hr.py` is the data-driven `RoundConfig` (collections, rubric, prompts) so Phase 4
>   rounds reuse the engine.
> - `reports/` — `synthesize.py` (LLM, reads state only) + `persist.py` (round+turns+report).
>   `db/repositories/` gained Round/Turn/Report repos (no schema change — tables existed).
>   `GET /sessions/{id}/report` serves the report + transcript.
> - `ws/handlers.py` — the placeholder responder is replaced by the graph: `/ws/session?
>   session_id=` (cookie-authed) loads the screened session into the initial state, speaks the
>   opening question, drives one graph turn per utterance, persists on completion.
> - Web: `screens/Interview.tsx` (live round) + `components/ReportView.tsx` + report render
>   on `SessionDetail` + "Start interview" wiring. The Phase-2 `VoiceTest` screen was removed
>   (the real interview screen + session-scoped WS supersede it).
>
> Phase 3 decisions (locked, still in force): added deps `chromadb` + `rank-bm25` (docs/02 §5
> rows); NO Redis — graph state is in-memory per WS connection via `MemorySaver` keyed by
> `session_id`, persisted to Postgres on completion (NFR-10 reconnect deferred). Graph↔voice =
> turn-processor + checkpointer (the graph runs to a staged utterance then ends; never blocks
> on the mic). HR corpus is a curated seed set under `ml/corpora/`. On the CPU-only box NFR-1
> latency is missed (≥3 model passes/turn) — `rerank_enabled` toggle + lean scorer are the
> levers; full latency work is Phase 6. Full plan: `docs/05-phase3-plan.md`.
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
