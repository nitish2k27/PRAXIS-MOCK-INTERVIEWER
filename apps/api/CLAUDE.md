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

## Phase 3 — DONE (HR round end-to-end)
The placeholder WS responder is replaced by the real per-round LangGraph loop. What exists:
1. **Retrieval** — `retrieval/chroma_store.py` (`ChromaStore`/`ChromaDBStore`/`FakeChromaStore`,
   embedding-agnostic, executor-offloaded), `retrieval/rerank.py` (`RerankAdapter`/`BgeReranker`/
   `FakeReranker`, honors `rerank_enabled`), `retrieval/hybrid.py` (`HybridRetriever`:
   dense⊕BM25 via RRF → rerank, `where` filters + `exclude_ids` anti-repetition).
   `retrieval/ingest.py` is the idempotent CLI loading `ml/corpora/*.jsonl`.
2. **Scoring** — `scoring/rubrics.py` (`Rubric`/`HR_RUBRIC`; aggregation + company-weight
   resolution here) and `scoring/scorer.py` (`ScorerAdapter`/`PromptedScorer`/`FakeScorer`).
   Rubric numbers come from the scorer, NEVER from an interviewer node. `lora_client.py` is a
   Phase-6 stub behind the same interface.
3. **Graph** — `schemas/state.py` is the ONE `GraphState`. `orchestrator/nodes.py` holds the
   nodes (intent/clarify/evaluate/plan/probe/report) + the conditional-edge gates;
   `orchestrator/graph.py` has `build_interview_graph` (+`MemorySaver`) and
   `InterviewEngine.start`/`.process_turn`. `orchestrator/bootstrap.py` seeds the initial state
   from a screened session. `rounds/hr.py` is the data-driven `RoundConfig`.
4. **Reports** — `reports/synthesize.py` (`ReportSynthesizer`, LLM, state-only) +
   `reports/persist.py` (round+turns+report via the new Round/Turn/Report repos; tables already
   existed). `GET /sessions/{id}/report` serves report + transcript.
5. **WS** — `ws/handlers.py` `VoiceSession` now drives the engine: `/ws/session?session_id=`
   (cookie auth), opening question on connect, one graph turn per utterance, `state_update`
   carries scores + round status, persistence on round completion. Barge-in / latency machinery
   unchanged.

Locked Phase-3 decisions: deps `chromadb` + `rank-bm25` only (docs/02 §5); NO Redis — graph
state is in-memory per WS connection via `MemorySaver` keyed by `session_id`, persisted to
Postgres on completion (NFR-10 reconnect deferred); turn-processor + checkpointer graph model;
curated HR corpus under `ml/corpora/`. Config knobs (retrieval N/RRF k/rerank toggle, loop
thresholds, band thresholds, scorer backend) are in `config.py` + `.env`. New module → test;
new adapter → interface + fake.

## Phase 4 — DONE (round controller + system-design round)
The Phase-3 single-round engine is now a gated multi-round funnel. The single `StateGraph` was
**extended** (not nested): still one compiled graph, one `MemorySaver` keyed by `session_id`, one
`GraphState`; all round sequencing/gating/early-exit is conditional edges. What exists:
1. **Controller** — `orchestrator/nodes.py` reuses the per-round nodes verbatim, made
   round-agnostic via `self._rounds[state.round_type]`, and adds `controller_setup` (round plan =
   `round_order ∩ profile round_mix ∩ enabled_rounds`), `round_summary` (snapshots a `RoundResult`
   + resets the per-round scratchpad), `advance_round`, `final_report`. New gates:
   `route_after_round` (advance iff `round_score ≥ round_gate_threshold` AND a next round exists,
   else early-exit) and the `round_summary`-terminal re-point. `graph.py` registers the nodes;
   `bootstrap.py` seeds `screening_competencies` + `round_weights` and lets the controller set
   `round_type`.
2. **System-design round** — `rounds/system_design.py` (`SYSTEM_DESIGN_ROUND`): scenario-anchored,
   `competency_mode="fixed"` with the five design dimensions, `uses_scenario=True`. `RoundConfig`
   grew `round_label`/`competency_mode`/`fixed_competencies`/`uses_scenario`/`scenario_*`/
   `round_intro`; `rounds/__init__.py` is the `ROUND_CONFIGS` registry. `scoring/rubrics.py` gained
   `SYSTEM_DESIGN_RUBRIC`. `ml/corpora/design_scenarios.jsonl` + `design_patterns.jsonl` ingest via
   `retrieval/ingest.py`.
3. **Cross-round report** — `schemas/report.py` `ReportData` gained `rounds`/`overall_score`;
   `reports/synthesize.py` synthesizes across `round_results`; `reports/persist.py`
   `persist_completed_session` writes N rounds + turns + ONE report (per-round breakdown rides in
   the report's existing JSON column — **no schema change**). `GET /sessions/{id}/report` returns
   the multi-round shape.
4. **WS** — `ws/handlers.py` emits `round_transition` before a new round's opening question;
   completion + persistence key off `session_complete` (not `round_complete`). `schemas/ws.py`
   added `RoundTransitionOut` + the round fields on `StateUpdateOut`.

Locked Phase-4 decisions: **no new deps, no DB schema change / Alembic migration**; one unified
controller graph (NOT nested subgraphs — preserves the turn-processor + checkpointer model); round
order is canonical config, not weight-ranked; `round_mix_json` weights double as cross-round report
aggregation weights (renormalized over rounds that ran); the system-design round's competencies ARE
its rubric dimensions. Config knobs (`round_order`/`enabled_rounds`/`round_gate_threshold`) live in
`config.py` + `.env`.

## Phase 5 — NEXT (coding round + sandbox)
Not started. Add the coding round: a `RoundConfig` reusing this controller, a sandbox adapter
(interface + fake) that runs candidate code against tests to feed the scorer, and `coding` joining
`enabled_rounds` (first in `round_order`). Do not build ahead of it.
