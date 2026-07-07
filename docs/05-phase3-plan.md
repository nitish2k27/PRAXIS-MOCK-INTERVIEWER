# Praxis — Phase 3 Execution Plan (HR round end-to-end)

> Status: planned, not started. This is the agreed build plan for Phase 3. Read with
> docs/01–04 and both CLAUDE.md files. Stay strictly within Phase 3 — no round
> controller, no system-design/coding rounds (those are Phase 4+).

## Goal (docs/03)
Replace the Phase-2 placeholder WS responder with the real **per-round LangGraph loop**,
so a full HR round runs over voice, handles clarifications instantly, scores per rubric,
synthesizes a report, and persists it for a returning user to re-open.

## Confirmed decisions
- **Deps added:** `chromadb`, `rank_bm25` (each gets a docs/02 §5 decision-log row).
  **No Redis client** — graph state lives in-memory per WS connection (LangGraph
  `MemorySaver` keyed by `session_id`); persist to Postgres on round completion.
  NFR-10 reconnect-restore is deferred to a later hardening pass.
- **Graph ↔ voice model:** **turn-processor + checkpointer.** The graph is invoked once
  per candidate utterance, runs to the point where it stages the next interviewer
  utterance, then ends. The existing `VoiceSession` keeps owning audio/VAD/STT/TTS/
  barge-in; only its placeholder `_respond()` is replaced with a `graph.ainvoke` call.
- **Corpus:** small curated HR question bank + company-style docs authored under `ml/`,
  loaded by an idempotent ingestion CLI.

## Architecture: how the graph fits the voice loop
`VoiceSession._respond()` (today: echo + one Groq call) becomes a single
`graph.ainvoke(transcript, config={thread_id: session_id})`. The graph
(`schemas/state.py` = ONE Pydantic `GraphState`) routes per turn:

```
            ┌─ start sentinel ──────────────► plan ─────► END (opening question staged)
intent ─────┼─ answer ─► evaluate ─► route ──► probe ───► END (follow-up staged)
 (entry,    │                          ├─────► plan ────► END (next-competency Q staged)
 conditional)│                         └─────► report ──► END (closing + round complete)
            ├─ clarification│hint│repeat ─────► clarify ─► END (instant reply, NOT scored)
            └─ done ───────────────────────────► report ─► END
```

- **`intent`** — prompted intent classifier: `answer | clarification | repeat | hint |
  done` (FR-11). Non-answers take the **light path** (`clarify`): no scoring, minimal/no
  retrieval (NFR-5).
- **`evaluate`** — hybrid-retrieve a grounding concept ref, call the **scoring module**
  (not the interviewer LLM) for rubric dimensions + a grounded qualitative critique,
  append a scored turn.
- **`route`** (conditional edge) — probe deeper / next competency / end, gated on score,
  `probe_depth_max`, coverage, `max_questions_per_round`, time budget.
- **`plan`** — coverage-aware: pick next competency, hybrid+rerank a question from the HR
  bank (archetype-filtered, anti-repetition), draft it.
- **`probe`** — targeted follow-up grounded in the specific gap.
- **`report`** — synthesize from accumulated state (no new retrieval/scoring), persist,
  stage closing line, mark round complete.

"Ask (voice)" from the architecture = staging the utterance + the WS loop's TTS; the
graph never blocks on a mic.

## Work breakdown (ordered, each step testable)

**1. Config + deps + decision log**
- `pyproject.toml`: add `chromadb`, `rank_bm25`. Add decision-log rows in docs/02 §5.
- `config.py` new typed settings (no magic numbers): `max_questions_per_round`,
  `probe_depth_max`, `round_advance_threshold`, `time_budget_min`; `chroma_persist_dir`,
  collection names (`hr_questions`, `company_styles`, `concept_refs`); `retrieval_n_dense`,
  `retrieval_n_sparse`, `retrieval_n_rerank`, `hybrid_rrf_k`, `rerank_enabled`,
  `reranker_model` (`BAAI/bge-reranker-base`); `scorer_backend="prompted"`.

**2. Retrieval plane** (new adapters → interface + fake each)
- `retrieval/chroma_store.py`: `ChromaStore` Protocol + persistent-client impl +
  `FakeChromaStore` (in-memory). `upsert` / `query(collection, embedding, n, where)`.
- `retrieval/rerank.py`: `RerankAdapter` + `BgeReranker` (CrossEncoder in executor) +
  `FakeReranker`; honor `rerank_enabled`.
- `retrieval/hybrid.py`: `HybridRetriever` = dense (embeddings+Chroma) ⊕ BM25 (rank_bm25,
  cached per collection) fused via RRF → rerank top-k, with metadata filters +
  anti-repetition (exclude asked ids).

**3. Corpus seed + ingestion** (`ml/corpora/`)
- Curated `hr_questions.jsonl` (~30–50, tagged `competency`/`difficulty`/`archetype`) +
  `company_styles.jsonl` + a few `concept_refs` for grounding.
- `retrieval/ingest.py` (CLI, like the seed scripts): embed + upsert into Chroma.
  Idempotent.

**4. Scoring module** (scores come from here, never the interviewer node)
- `scoring/rubrics.py`: HR rubric dims (communication, structure/STAR, specificity, fit)
  + weight resolution from the company profile.
- `scoring/scorer.py`: `ScorerAdapter` Protocol + `PromptedScorer` (LLM-backed, MVP) +
  `FakeScorer`. `lora_client.py` stays a stub for Phase 6 (same interface).

**5. Graph state + nodes + graph**
- `schemas/state.py`: full `GraphState` Pydantic model (session/user/profile ids, config,
  competencies, resume/jd summaries, persona, rubric weights, round status + stage, turns,
  asked-ids, probe_depth, pending utterance + `should_score`, last_intent, round_score,
  report).
- `orchestrator/nodes.py`: `intent`, `clarify`, `evaluate`, `route`, `plan`, `probe`,
  `report` (async; LLM/scorer/retriever injected, not imported as SDKs).
- `orchestrator/graph.py`: assemble nodes + conditional edges + `MemorySaver`;
  `build_interview_graph()` + a thin `InterviewEngine.process_turn(state, transcript)`.

**6. HR round wiring** (`rounds/hr.py`)
- Data-driven HR round config: collection names, rubric, archetype filters,
  opening/probe/closing prompt templates — so Phase 4 rounds reuse the engine.

**7. Reports** (`reports/`)
- `schemas/report.py` + `reports/synthesize.py` (LLM, reads state only): overall band,
  per-competency (score + evidence quote), strengths, gaps, remediation.
- `db/repositories/`: add `RoundRepository`, `TurnRepository`, `ReportRepository`
  (tables already exist — no schema change).

**8. WS integration** (`ws/handlers.py`, `main.py`)
- `/ws/session?session_id=…` with auth; load the screened `InterviewSession` (competency
  map, persona, profile) → build initial `GraphState`.
- On connect → invoke graph with start sentinel → speak opening question.
- Per turn: STT → `engine.process_turn` → `state_update` (per-turn scores + round status)
  + TTS the staged utterance. Clarify path is the instant lane.
- On round complete → persist rounds/turns/report to Postgres; mark session completed.

**9. Web** (`apps/web`)
- Real interview screen (extend/replace VoiceTest): connect with `session_id`, show
  interviewer text, listening/thinking/speaking, transcript, per-turn rubric chips,
  completion → report link.
- `SessionDetail`: fetch + render the report (band, per-competency + evidence,
  strengths/gaps/remediation). Wire "Start interview" after screening.

**10. Quality gate + docs**
- Tests for every new module (graph end-to-end turn sequence, intent routing,
  hybrid+rerank, scorer, report synth, repos, ingestion smoke; extend
  `tests/ws/test_voice_loop.py`). Vitest for new web components.
- `ruff` / `ruff format` / `mypy` / `pytest` and `tsc` / eslint / prettier / vitest all
  clean.
- Update root + `apps/api` `CLAUDE.md` (Phase 3 → DONE summary; Phase 4 next).

## Known tradeoff to flag during build
On the CPU-only dev box (Whisper `base.en`, slow HF), per-turn = retrieval + rerank +
scorer + generation ≥ 3 model passes, so NFR-1 (≤1.2 s) will likely be missed on real
models. Levers already in the plan: `rerank_enabled` toggle, lean prompted-scorer call,
latency logged per leg. Full NFR-1/NFR-6 (LoRA + async critique) is explicitly Phase 6 —
do not over-engineer it now.

## Definition of done
A full HR round runs over voice, handles clarifications instantly without scoring them,
scores answers per the HR rubric grounded against retrieval, synthesizes and persists a
report, and a returning user can re-open that report. Ask before deviating from the locked
stack, the graph topology above, or the DB schema.
