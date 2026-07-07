# Praxis — Phase 4 Execution Plan (round controller + system-design round)

> Status: **DONE** (2026-07-07). This was the agreed build plan for Phase 4; it is now built —
> see the Phase-4 DONE summaries in root + apps/api + apps/web CLAUDE.md. Read with
> docs/01–04, docs/05 (UI/UX + Phase-3 plan), and both CLAUDE.md files. Stay strictly
> within Phase 4 — **no coding round** (that is Phase 5) and **no LoRA scorer / eval harness**
> (Phase 6). Build only what turns the single HR round into a gated multi-round funnel with a
> second, cheap round and one combined report.

## Goal (docs/03 Phase 4)
Turn the Phase-3 single-round engine into a **real multi-round funnel**: a top-level
round-controller LangGraph state machine sequences the rounds a company profile calls for,
gates between them on the round score (with early exit), a **system-design round** (a new
`RoundConfig` reusing the Phase-3 engine + a design corpus) runs before HR, and the report
node becomes true **cross-round synthesis**.

**Done when:** `screening → system-design → HR` runs as **one gated session over voice** that
produces **one combined report** a returning user can re-open, with per-round breakdown.

## Confirmed decisions (the load-bearing ones — confirm before build)

1. **No new dependencies, no DB schema change.** Everything Phase 4 needs already exists:
   `chromadb` + `rank-bm25` (Phase 3), the `rounds` / `turns` / `reports` tables (docs/01 §9.1,
   created in the Phase-0 migration), and `company_profiles.round_mix_json`. Phase 4 adds **zero**
   rows to the docs/02 §5 decision log and **zero** Alembic migrations. If any of that turns out
   false, stop and ask.

2. **One unified controller graph — NOT nested subgraphs.** The controller is not a second
   compiled graph that runs per-round subgraphs to completion; that would break the locked
   **turn-processor + checkpointer** model (the graph must run to a staged utterance and END,
   never block on the mic). Instead we **extend the existing single `StateGraph`** with a handful
   of controller nodes (`controller_setup`, `round_summary`, `advance_round`, `final_report`) and
   re-point the round-terminal edges. The per-round nodes (`intent/clarify/evaluate/plan/probe`)
   are **reused verbatim**, made round-agnostic by looking up the *current* round's `RoundConfig`
   from state on each call. Result: still **one graph, one `MemorySaver` keyed by `session_id`,
   one Pydantic `GraphState`**, and **all round sequencing / gating / early-exit is conditional
   edges** — every non-negotiable intact.

3. **Round order = canonical config order ∩ the profile's rounds ∩ enabled rounds.** The
   controller derives the round plan from `settings.round_order` (canonical:
   `["coding", "system_design", "hr"]`) filtered to the round types present in the profile's
   `round_mix_json` **and** in `settings.enabled_rounds` (Phase 4 = `["system_design", "hr"]`;
   `coding` joins in Phase 5). For all three seeded archetypes this yields `["system_design",
   "hr"]`, satisfying the "Done when". The `round_mix_json` **weights** are reused as the
   **cross-round report aggregation weights** (renormalized over the rounds that ran), not for
   ordering. No `round_mix` data change, no reliance on JSON key order.

4. **System-design round = scenario-anchored, dimensions-as-competencies (docs/01 §4.2).** The
   round opens by retrieving **one** scenario ("design a rate limiter…"), then probes the five
   design dimensions **of that scenario** coverage-aware. To reuse the engine, the round's
   "competencies" are seeded from the rubric dimensions (requirements, components, tradeoffs,
   scalability, data-modeling), each weight 1.0, instead of from the screening competency map.
   This is the one place the shared `plan` node gains a small, **config-gated** branch (scenario
   retrieval on round-open + scenario-grounded dimension probes); everything else is shared.

5. **Gate + early exit.** After a round finishes, `route_after_round` compares the round score to
   `settings.round_gate_threshold`: at/above → advance to the next round; below (or no rounds
   left) → jump straight to `final_report` (partial funnel, early exit). This is a conditional
   edge, not Python sequencing.

## Architecture: how the controller fits the voice loop

The graph stays the Phase-3 **turn-processor**: `InterviewEngine.start()` stages the opening
utterance; each `process_turn(session_id, transcript)` runs `START → … → END` staging **exactly
one** interviewer utterance, then ends. Between rounds, the transition happens *inside one
invocation* (the last answer of round N runs `evaluate → round_summary → advance_round → plan`,
staging round N+1's opening question), which is exactly the moment the WS layer announces the new
round.

```
START ─ entry_router ─┬─ is_start ─► controller_setup ─► plan ─► END           (round 0 opening staged)
                      └─ else ─────► intent ─┬─ answer ─► evaluate ─ route_after_eval ─┬─ probe ─► END
                                             │                                          ├─ plan ─► END   (next-competency Q)
                                             │                                          └─ round_summary ─┐
                                             ├─ clarify│hint│repeat ─► clarify ─► END   (instant, unscored) │
                                             └─ done ───────────────► round_summary ────────────────────────┤
                                                                                                            ▼
                                                              round_summary ─ route_after_round ─┬─ advance_round ─► plan ─► END  (next round opening)
                                                                                                 └─ final_report ─► END          (session complete, closing staged)
```

New / changed control flow:
- **`controller_setup`** (session start): build `round_plan` (decision 3), set
  `current_round_index=0`, set `round_type` to the first round, seed that round's working
  `competencies` (screening map for HR; fixed dimensions for system-design), set
  `round_opening=True`. Flows into `plan`.
- **`plan`** (reused, now round-aware + scenario branch): on `round_opening`, give a round intro
  and — if `RoundConfig.uses_scenario` and no scenario set — retrieve + store the scenario and
  pose it; otherwise pick the next uncovered competency/dimension and draft its question. Clears
  `round_opening`.
- **`evaluate` / `probe` / `clarify` / `intent`** (reused): identical logic, but each reads
  `self._rounds[state.round_type]` for prompts/collections/rubric instead of a single bound
  config.
- **`route_after_eval`**: `probe` / `plan` as today, but the round-terminal branch now targets
  **`round_summary`** (was `report`). `intent_router`'s `done` also targets `round_summary`.
- **`round_summary`**: compute the current round score (`_aggregate_round`) + band, snapshot a
  `RoundResult` (round_type, score, band, a copy of this round's `turns` + `competencies`) into
  `round_results`, reset the per-round scratchpad (`turns`, `asked_question_ids`,
  `current_competency/question`, `scenario`, counters).
- **`route_after_round`**: `advance_round` if `score >= round_gate_threshold` **and** a next round
  exists; else `final_report` (decision 5).
- **`advance_round`**: `current_round_index += 1`, set `round_type` to the next round, seed its
  competencies, set `round_opening=True` and `pending_round_transition` (round label + index +
  intro), flow into `plan`.
- **`final_report`**: ensure the last round is snapshotted, run cross-round synthesis over
  `round_results`, set `session_complete=True`, stage the spoken closing.

## Work breakdown (ordered, each step testable)

**1. Config (no magic numbers; no new deps)**
- `config.py`: `round_order: list[str] = ["coding","system_design","hr"]`,
  `enabled_rounds: list[str] = ["system_design","hr"]`, `round_gate_threshold: float = 0.4`,
  `chroma_collection_design_scenarios = "design_scenarios"`,
  `chroma_collection_design_patterns = "design_patterns"`. `.env.example` documents them.

**2. State — extend the one `GraphState` (schemas/state.py)**
- Add multi-round fields: `round_weights: dict[str,float]`, `round_plan: list[str]`,
  `current_round_index: int = 0`, `round_opening: bool = False`,
  `screening_competencies: list[CompetencyState]` (HR source, seeded once),
  `scenario: str | None`, `scenario_ref: str | None`,
  `round_results: list[RoundResult]`, `session_complete: bool = False`,
  `pending_round_transition: RoundTransition | None`.
- New models `RoundResult` (round_type, score, band, competencies, turns) and `RoundTransition`
  (round_type, round_label, round_index, total_rounds, intro). `round_type` stays the **current**
  round (no longer hardcoded at bootstrap). Keep `round_complete`/`round_score`/`report` for
  backward-compatible reads, but `session_complete` is the new terminal signal.

**3. Scoring — system-design rubric (scoring/rubrics.py)**
- Add `SYSTEM_DESIGN_RUBRIC` (dimensions: `requirements`, `components`, `tradeoffs`,
  `scalability`, `data_modeling`, weights summing to 1). Aggregation/`resolve_rubric` already
  generic — no change.

**4. Rounds — registry + system-design config (rounds/)**
- `rounds/hr.py`: extend `RoundConfig` with `round_label: str`, `competency_mode:
  Literal["screening","fixed"] = "screening"`, `fixed_competencies: list[FixedCompetency] = []`,
  `uses_scenario: bool = False`, `scenario_collection: str | None = None`, and a
  `scenario_system` / round-intro prompt. HR keeps `competency_mode="screening"`.
- `rounds/system_design.py`: `SYSTEM_DESIGN_ROUND` — `question_collection =
  design_scenarios`, `grounding_collection = design_patterns`, `rubric = SYSTEM_DESIGN_RUBRIC`,
  `competency_mode="fixed"` with the five dimensions, `uses_scenario=True`,
  `scenario_collection=design_scenarios`, and scenario-posing / dimension-probe / clarify prompts
  (two-way constraint answers: "assume 10M users").
- `rounds/__init__.py`: `ROUND_CONFIGS: dict[str, RoundConfig] = {"hr": HR_ROUND,
  "system_design": SYSTEM_DESIGN_ROUND}`.

**5. Orchestrator — controller nodes + round-agnostic nodes (orchestrator/nodes.py, graph.py)**
- `InterviewNodes.__init__` takes `rounds: Mapping[str, RoundConfig]`; every node resolves
  `cfg = self._rounds[state.round_type]`. Add `controller_setup`, `round_summary`,
  `advance_round`, `final_report`. `plan` gains the round-open/scenario branch; `route_after_eval`
  + `intent_router` re-point their terminal to `round_summary`; add `route_after_round`.
- `graph.py`: register the new nodes + edges (see diagram). `build_interview_graph(rounds=
  ROUND_CONFIGS, …)`. `InterviewEngine.start/process_turn` signatures unchanged.
- `orchestrator/bootstrap.py`: seed `round_weights` from `profile.round_mix_json`,
  `screening_competencies` from the screening map; **do not** fix `round_type` (controller_setup
  sets it). Leave `competencies` empty (seeded per round-open).

**6. Corpus + ingestion (ml/corpora/, retrieval/ingest.py)**
- `design_scenarios.jsonl` (~8–12 scenarios: rate limiter, URL shortener, news feed, chat,
  notification service…; fields `id,text,role,difficulty,archetype`).
- `design_patterns.jsonl` (~10–15 grounding refs keyed by `dimension`; fields `id,text,dimension,
  topic`).
- `ingest.py`: add both to `CORPUS_FILES`. Still idempotent.

**7. Reports — cross-round synthesis + persistence (schemas/report.py, reports/)**
- `schemas/report.py`: `ReportData` gains `rounds: list[RoundReport]` (round_type, score, band,
  per-competency w/ evidence); top-level `overall_band` + `overall_score` + cross-round
  `summary/strengths/gaps/remediation/closing`. Overall score = round_weights-weighted mean of
  round scores; `band_for_score` reused.
- `reports/synthesize.py`: `synthesize(state, *, overall_score, overall_band)` reads
  `round_results` (state only, no new retrieval/scoring) and writes the cross-round narrative +
  per-round evidence. Update `FakeReportSynthesizer` in lockstep.
- `reports/persist.py`: `persist_completed_session(session, state)` — iterate `round_results`,
  write each as a `Round` (+ its `Turn`s) via the existing repos, then **one** `Report` with the
  cross-round fields; mark the session completed. No schema change.

**8. WS integration (schemas/ws.py, ws/handlers.py)**
- `schemas/ws.py`: add `RoundTransitionOut` (`type:"round_transition"`, round_type, round_label,
  round_index, total_rounds, intro); extend `StateUpdateOut` with `round_type`, `round_index`,
  `total_rounds`, `session_complete`.
- `ws/handlers.py`: `VoiceSession` emits `RoundTransitionOut` when
  `state.pending_round_transition` is present (before `interviewer_text`); persistence trigger and
  `_finish_speaking` switch from `round_complete` to `session_complete`; `_persist` calls
  `persist_completed_session`. Barge-in / latency machinery unchanged.

**9. Sessions route (routes/sessions.py)**
- `GET /sessions/{id}/report`: return `overall_band` + `overall_score` + a `rounds` array (each:
  type, score, band, per-competency, per-round transcript) instead of a single `rounds[0]`
  transcript. Keep back-compat fields the SPA still reads where cheap.

**10. Web — multi-round UI (apps/web)**
- `lib/wsMessages.ts`: `RoundTransitionMsg` + new `StateUpdateMsg` fields.
- `lib/voiceClient.ts`: handle `round_transition`; `onRoundTransition` callback; drive completion
  off `session_complete`.
- `screens/Interview.tsx`: top-bar "Round X of N · <Label>" (docs/05), transition banner,
  session-complete banner → report.
- `components/RoundSection.tsx` (new, per docs/05 inventory) + `components/ReportView.tsx`:
  overall band/score + collapsible per-round sections (round score, rubric dims, evidence).
- `lib/api.ts`: `Report` type gains `rounds[]`; `SessionDetail.tsx` heading → "Interview report",
  render multi-round.

**11. Quality gate + docs**
- Tests for every new/changed module: **controller end-to-end** (screening → system-design → HR →
  report driven turn-by-turn with fakes: asserts round_plan, transition, gate/early-exit,
  `round_results`, `session_complete`, cross-round report), `route_after_round` gate + early-exit
  units, system-design `RoundConfig`/rubric/scenario seeding, `plan` scenario branch,
  cross-round synth, `persist_completed_session` (N rounds + 1 report), sessions-route multi-round
  shape, new-corpus ingestion smoke, extend `tests/ws/test_voice_loop.py` for `round_transition` +
  `session_complete` persistence. Vitest for `RoundSection`, multi-round `ReportView`, transition
  handling.
- `ruff` / `ruff format` / `mypy` / `pytest` and `tsc` / eslint / prettier / vitest all clean.
- Update root + `apps/api` + `apps/web` `CLAUDE.md` (Phase 4 → DONE summary; Phase 5 next) and the
  "Current phase" line.

## Known tradeoffs to flag during build
- **Latency compounds across rounds** but not per turn — each turn is still one round's
  retrieval+rerank+scorer+generation, so NFR-1 is no worse than Phase 3 (still missed on the
  CPU-only box; `rerank_enabled` + lean scorer remain the levers; real fix is Phase 6).
- **System-design "competencies" are the rubric dimensions, not JD competencies** — deliberate
  reuse of the engine (decision 4); the report labels them as design dimensions so it reads
  correctly.
- **Round order is canonical, not weight-ranked** (decision 3) — keeps the "Done when" ordering
  stable across archetypes without a data migration; making order profile-explicit is a later
  refinement.

## Definition of done
`screening → system-design → HR` runs as one voice session: the controller sequences the two
rounds from the profile, announces the transition, gates on the round score (early-exits below
threshold), scores each round against its own rubric grounded in retrieval, synthesizes and
persists **one cross-round report** (N `rounds` + `turns` + one `report` row), and a returning
user re-opens it with a per-round breakdown. Ask before deviating from the locked stack, the graph
topology above, or (especially) touching the DB schema — none of which Phase 4 should require.
```
