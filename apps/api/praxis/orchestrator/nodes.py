"""LangGraph node implementations for the multi-round interview controller (docs/01 §3.5, Phase 4).

Nodes are methods on `InterviewNodes`, bound to the adapters (LLM, scorer, hybrid retriever,
report synthesizer) so they never import a provider SDK, and to the round registry so they are
round-agnostic — each node resolves the *current* round's `RoundConfig` from
`state.round_type`. Each node reads the single `GraphState` and returns a partial update dict.

Control flow is entirely conditional edges (`entry_router`, `intent_router`, `route_after_eval`,
`route_after_round`) plus the controller nodes (`controller_setup`, `round_summary`,
`advance_round`, `final_report`) — no imperative round sequencing. Per invocation (one candidate
utterance) the graph runs from START to a terminal node that stages `pending_utterance`, then
ends; the WS layer speaks it and calls back with the next utterance. Rubric numbers come from the
scorer; the LLM only generates utterances.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from praxis.config import settings
from praxis.orchestrator.llm import LLMAdapter
from praxis.reports.synthesize import ReportSynthesizer
from praxis.retrieval.hybrid import HybridRetriever
from praxis.rounds import ROUND_CONFIGS, RoundConfig
from praxis.schemas.report import band_for_score
from praxis.schemas.state import (
    CompetencyState,
    GraphState,
    RoundResult,
    RoundTransition,
    TurnRecord,
)
from praxis.scoring.rubrics import resolve_rubric
from praxis.scoring.scorer import ScorerAdapter

_VALID_INTENTS = {"answer", "clarification", "repeat", "hint", "done"}


class _IntentOut(BaseModel):
    intent: str = "answer"


class _QuestionOut(BaseModel):
    question: str = ""


class _ClarifyOut(BaseModel):
    reply: str = ""


def _normalize_intent(raw: str) -> str:
    value = (raw or "").strip().lower()
    return value if value in _VALID_INTENTS else "answer"


def _select_competency(state: GraphState) -> CompetencyState | None:
    """Coverage-aware: the highest-weight competency/dimension not yet asked this round."""
    unasked = [c for c in state.competencies if c.asked_count == 0]
    if not unasked:
        return None
    return max(unasked, key=lambda c: c.weight)


def _has_next_competency(state: GraphState) -> bool:
    return any(c.asked_count == 0 for c in state.competencies)


def _update_competency_score(
    competencies: list[CompetencyState], name: str | None, turns: list[TurnRecord]
) -> list[CompetencyState]:
    if name is None:
        return competencies
    overalls = [
        t.overall
        for t in turns
        if t.speaker == "candidate" and t.competency == name and t.overall is not None
    ]
    mean = sum(overalls) / len(overalls) if overalls else None
    return [c.model_copy(update={"score": mean}) if c.name == name else c for c in competencies]


def _aggregate_round(competencies: list[CompetencyState]) -> float | None:
    """Weighted mean of this round's competency scores."""
    scored = [(c.weight, c.score) for c in competencies if c.score is not None]
    total = sum(w for w, _ in scored)
    if not scored or total <= 0:
        return None
    return sum(w * s for w, s in scored) / total


def _aggregate_session(results: list[RoundResult], weights: Mapping[str, float]) -> float | None:
    """Cross-round overall: round-weighted mean over rounds that produced a score (renormalized).

    Missing weights default to 1.0 so an unweighted run is a plain mean.
    """
    scored = [
        (float(weights.get(r.round_type, 1.0)), r.score) for r in results if r.score is not None
    ]
    total = sum(w for w, _ in scored)
    if not scored or total <= 0:
        return None
    return sum(w * s for w, s in scored) / total


def _build_round_plan(state: GraphState) -> list[str]:
    """Canonical round order ∩ the profile's rounds ∩ enabled rounds (Phase 4 decision 3)."""
    profile_rounds = set(state.round_weights)
    enabled = set(settings.enabled_rounds)
    plan = [
        r
        for r in settings.round_order
        if r in enabled and (r in profile_rounds if profile_rounds else True)
    ]
    if plan:
        return plan
    # Fallbacks: the profile named none of the enabled rounds, or config is empty.
    fallback = [r for r in settings.round_order if r in enabled]
    return fallback or ([state.round_type] if state.round_type else [])


def _seed_competencies(state: GraphState, cfg: RoundConfig) -> list[CompetencyState]:
    """Seed a round's working competencies: fixed dimensions, or the screening map (HR)."""
    if cfg.competency_mode == "fixed":
        return [CompetencyState(name=f.name, weight=f.weight) for f in cfg.fixed_competencies]
    source = state.screening_competencies or state.competencies
    return [c.model_copy(deep=True) for c in source]


class InterviewNodes:
    def __init__(
        self,
        *,
        llm: LLMAdapter,
        scorer: ScorerAdapter,
        retriever: HybridRetriever,
        synthesizer: ReportSynthesizer,
        rounds: Mapping[str, RoundConfig] = ROUND_CONFIGS,
    ) -> None:
        self._llm = llm
        self._scorer = scorer
        self._retriever = retriever
        self._synthesizer = synthesizer
        self._rounds = rounds

    def _cfg(self, state: GraphState) -> RoundConfig:
        return self._rounds[state.round_type]

    # --- controller: session start -------------------------------------------------------

    async def controller_setup(self, state: GraphState) -> dict[str, Any]:
        """Build the round plan and open the first round (flows straight into `plan`)."""
        plan = _build_round_plan(state)
        round_type = plan[0] if plan else state.round_type
        cfg = self._rounds[round_type]
        return {
            "round_plan": plan,
            "current_round_index": 0,
            "round_type": round_type,
            "competencies": _seed_competencies(state, cfg),
            "round_opening": True,
            "session_complete": False,
        }

    # --- intent classification ----------------------------------------------------------

    async def intent(self, state: GraphState) -> dict[str, Any]:
        cfg = self._cfg(state)
        out = await self._llm.complete_json(
            prompt=(
                f"Current question: {state.current_question or '(none yet)'}\n"
                f"Candidate said: {state.incoming_transcript or ''}\nReturn JSON."
            ),
            schema=_IntentOut,
            system=cfg.intent_system,
        )
        # A fresh candidate turn clears any stale round-transition announcement.
        return {"last_intent": _normalize_intent(out.intent), "pending_round_transition": None}

    # --- light path (two-way interaction; not scored, NFR-5) ----------------------------

    async def clarify(self, state: GraphState) -> dict[str, Any]:
        cfg = self._cfg(state)
        text = state.incoming_transcript or ""
        if state.last_intent == "repeat":
            utterance = state.current_question or "Let's start — tell me a bit about yourself."
        else:
            out = await self._llm.complete_json(
                prompt=(
                    f"The question was: {state.current_question or '(none)'}\n"
                    f"The candidate said: {text}\nGive a brief helpful reply. Return JSON."
                ),
                schema=_ClarifyOut,
                system=cfg.clarify_system,
            )
            utterance = out.reply.strip() or "Take your time — answer however you'd like."
        turn = TurnRecord(
            seq=len(state.turns), speaker="candidate", text=text, intent=state.last_intent
        )
        return {
            "turns": [*state.turns, turn],
            "pending_utterance": utterance,
            "pending_kind": "clarify",
            "should_score": False,
            "last_score": None,
            "incoming_transcript": None,
        }

    # --- evaluation (grounded retrieval + rubric scorer) --------------------------------

    async def evaluate(self, state: GraphState) -> dict[str, Any]:
        cfg = self._cfg(state)
        answer = state.incoming_transcript or ""
        comp = state.current_competency
        grounding_docs = await self._retriever.search(
            collection=cfg.grounding_collection,
            query=comp or answer,
            top_n=settings.retrieval_n_rerank,
        )
        grounding = [d.text for d in grounding_docs]
        refs = [d.id for d in grounding_docs]

        rubric = resolve_rubric(cfg.rubric, state.rubric_weights)
        score = await self._scorer.score(
            question=state.current_question or "",
            answer=answer,
            rubric=rubric,
            grounding=grounding,
        )
        turn = TurnRecord(
            seq=len(state.turns),
            speaker="candidate",
            text=answer,
            intent="answer",
            competency=comp,
            question=state.current_question,
            scores=score.dimensions,
            overall=score.overall,
            critique=score.critique,
            refs=refs,
        )
        turns = [*state.turns, turn]
        competencies = _update_competency_score(state.competencies, comp, turns)
        return {
            "turns": turns,
            "competencies": competencies,
            "last_score": score.model_dump(),
            "should_score": True,
            "incoming_transcript": None,
        }

    # --- planning (coverage-aware question selection, round-aware) ----------------------

    async def plan(self, state: GraphState) -> dict[str, Any]:
        cfg = self._cfg(state)
        opening = state.round_opening
        if cfg.uses_scenario:
            utterance, comp, used_ref, extra = await self._plan_scenario(state, cfg, opening)
        else:
            utterance, comp, used_ref = await self._plan_question(state, cfg, opening)
            extra = {}

        turn = TurnRecord(
            seq=len(state.turns),
            speaker="interviewer",
            text=utterance,
            competency=comp.name if comp else None,
            question=utterance,
            refs=[used_ref] if used_ref else [],
        )
        competencies = [
            c.model_copy(update={"asked_count": c.asked_count + 1})
            if comp and c.name == comp.name
            else c
            for c in state.competencies
        ]
        asked_ids = (
            [*state.asked_question_ids, used_ref] if used_ref else list(state.asked_question_ids)
        )
        return {
            **extra,
            "turns": [*state.turns, turn],
            "competencies": competencies,
            "asked_question_ids": asked_ids,
            "current_competency": comp.name if comp else None,
            "current_question": utterance,
            "probe_depth": 0,
            "questions_asked": state.questions_asked + 1,
            "pending_utterance": utterance,
            "pending_kind": "question",
            "is_start": False,
            "round_opening": False,
            "incoming_transcript": None,
        }

    async def _plan_question(
        self, state: GraphState, cfg: RoundConfig, opening: bool
    ) -> tuple[str, CompetencyState | None, str | None]:
        comp = _select_competency(state)
        query = comp.name if comp else "your background and experience"
        docs = await self._retriever.search(
            collection=cfg.question_collection,
            query=query,
            where=cfg.question_where(state.archetype),
            exclude_ids=set(state.asked_question_ids),
            top_n=settings.retrieval_n_rerank,
        )
        chosen = docs[0] if docs else None
        base_q = chosen.text if chosen else f"Tell me about a time that shows your {query}."
        system = cfg.question_system.format(persona=state.persona or {})
        lead = "Open the round warmly, then ask" if opening else "Ask"
        out = await self._llm.complete_json(
            prompt=f"{lead}: {base_q}\nReturn JSON.", schema=_QuestionOut, system=system
        )
        return out.question.strip() or base_q, comp, (chosen.id if chosen else None)

    async def _plan_scenario(
        self, state: GraphState, cfg: RoundConfig, opening: bool
    ) -> tuple[str, CompetencyState | None, str | None, dict[str, Any]]:
        """Scenario-anchored planning (system design): retrieve the scenario on open, then ask a
        scenario-grounded question about the next uncovered design dimension."""
        extra: dict[str, Any] = {}
        used_ref: str | None = None
        scenario_text = state.scenario
        if opening and scenario_text is None:
            docs = await self._retriever.search(
                collection=cfg.scenario_collection or cfg.question_collection,
                query=f"system design scenario for a {state.archetype} interview",
                where=cfg.question_where(state.archetype),
                exclude_ids=set(state.asked_question_ids),
                top_n=settings.retrieval_n_rerank,
            )
            chosen = docs[0] if docs else None
            scenario_text = (
                chosen.text
                if chosen
                else "Design a URL shortening service that scales to millions of daily users."
            )
            scenario_ref = chosen.id if chosen else None
            extra = {"scenario": scenario_text, "scenario_ref": scenario_ref}
            used_ref = scenario_ref  # anti-repeat only the scenario doc

        comp = _select_competency(state)
        dimension = comp.name if comp else "overall design"
        desc = next(
            (f.description for f in cfg.fixed_competencies if f.name == dimension), dimension
        )
        system_str = cfg.scenario_system if opening else cfg.question_system
        system = (system_str or cfg.question_system).format(persona=state.persona or {})
        lead = (
            "Introduce the round and present this scenario, then ask about"
            if opening
            else "Ask a focused question about"
        )
        out = await self._llm.complete_json(
            prompt=(
                f"Design scenario: {scenario_text}\n"
                f"{lead} the '{dimension}' aspect ({desc}).\nReturn JSON."
            ),
            schema=_QuestionOut,
            system=system,
        )
        utterance = out.question.strip() or f"For this system, walk me through the {dimension}."
        return utterance, comp, used_ref, extra

    # --- probing (targeted follow-up) ---------------------------------------------------

    async def probe(self, state: GraphState) -> dict[str, Any]:
        cfg = self._cfg(state)
        critique = (state.last_score or {}).get("critique", "")
        last_answer = next((t.text for t in reversed(state.turns) if t.speaker == "candidate"), "")
        system = cfg.probe_system.format(persona=state.persona or {})
        out = await self._llm.complete_json(
            prompt=(
                f"Question asked: {state.current_question or ''}\n"
                f"Candidate answer: {last_answer}\n"
                f"Gap to probe: {critique}\nReturn JSON."
            ),
            schema=_QuestionOut,
            system=system,
        )
        utterance = out.question.strip() or "Can you give a specific example with the outcome?"
        turn = TurnRecord(
            seq=len(state.turns),
            speaker="interviewer",
            text=utterance,
            competency=state.current_competency,
            question=utterance,
        )
        return {
            "turns": [*state.turns, turn],
            "current_question": utterance,
            "probe_depth": state.probe_depth + 1,
            "questions_asked": state.questions_asked + 1,
            "pending_utterance": utterance,
            "pending_kind": "probe",
            "incoming_transcript": None,
        }

    # --- controller: round end ----------------------------------------------------------

    async def round_summary(self, state: GraphState) -> dict[str, Any]:
        """Score + snapshot the finished round, then reset the per-round scratchpad."""
        cfg = self._cfg(state)
        score = _aggregate_round(state.competencies)
        band = band_for_score(score)
        result = RoundResult(
            round_type=state.round_type,
            round_label=cfg.round_label,
            score=score,
            band=band,
            competencies=[c.model_copy(deep=True) for c in state.competencies],
            turns=[t.model_copy(deep=True) for t in state.turns],
        )
        return {
            "round_results": [*state.round_results, result],
            "round_score": score,
            # reset the per-round scratchpad for the next round
            "turns": [],
            "asked_question_ids": [],
            "current_competency": None,
            "current_question": None,
            "probe_depth": 0,
            "questions_asked": 0,
            "scenario": None,
            "scenario_ref": None,
        }

    async def advance_round(self, state: GraphState) -> dict[str, Any]:
        """Move to the next round in the plan and stage its opening (flows into `plan`)."""
        next_index = state.current_round_index + 1
        round_type = state.round_plan[next_index]
        cfg = self._rounds[round_type]
        transition = RoundTransition(
            round_type=round_type,
            round_label=cfg.round_label,
            round_index=next_index,
            total_rounds=len(state.round_plan),
            intro=cfg.round_intro,
        )
        return {
            "current_round_index": next_index,
            "round_type": round_type,
            "competencies": _seed_competencies(state, cfg),
            "round_opening": True,
            "pending_round_transition": transition,
        }

    async def final_report(self, state: GraphState) -> dict[str, Any]:
        """Cross-round synthesis over the finished-round snapshots; stage the spoken closing."""
        overall_score = _aggregate_session(state.round_results, state.round_weights)
        overall_band = band_for_score(overall_score)
        report = await self._synthesizer.synthesize(
            state, overall_score=overall_score, overall_band=overall_band
        )
        turn = TurnRecord(seq=len(state.turns), speaker="interviewer", text=report.closing)
        return {
            "turns": [*state.turns, turn],
            "session_complete": True,
            "round_complete": True,  # back-compat terminal signal
            "report": report.model_dump(),
            "pending_utterance": report.closing,
            "pending_kind": "closing",
            "should_score": False,
            "last_score": None,
            "incoming_transcript": None,
            "pending_round_transition": None,
        }


# --- conditional edges (gates) ----------------------------------------------------------


def entry_router(state: GraphState) -> str:
    return "controller_setup" if state.is_start else "intent"


def intent_router(state: GraphState) -> str:
    intent = state.last_intent
    if intent in ("clarification", "repeat", "hint"):
        return "clarify"
    if intent == "done":
        return "round_summary"
    return "evaluate"


def route_after_eval(state: GraphState) -> str:
    overall = float((state.last_score or {}).get("overall", 0.0))
    if state.questions_asked >= settings.max_questions_per_round:
        return "round_summary"
    if overall < settings.round_advance_threshold and state.probe_depth < settings.probe_depth_max:
        return "probe"
    if _has_next_competency(state):
        return "plan"
    return "round_summary"


def route_after_round(state: GraphState) -> str:
    """Gate + early exit (Phase 4 decision 5): advance only if the round cleared the gate AND a
    next round exists; otherwise finish the session (partial funnel)."""
    score = state.round_score
    has_next = state.current_round_index + 1 < len(state.round_plan)
    if has_next and score is not None and score >= settings.round_gate_threshold:
        return "advance_round"
    return "final_report"
