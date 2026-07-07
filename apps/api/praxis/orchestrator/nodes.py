"""LangGraph node implementations for the per-round interview loop (docs/01 §3.5).

Nodes are methods on `InterviewNodes`, bound to the adapters (LLM, scorer, hybrid retriever,
report synthesizer) so they never import a provider SDK. Each node reads the single
`GraphState` and returns a partial update dict. The conditional edges (`entry_router`,
`intent_router`, `route_after_eval`) are the gates — no imperative sequencing.

Per invocation (one candidate utterance) the graph runs from START to a terminal node that
stages `pending_utterance`, then ends; the WS layer speaks it and calls back with the next
utterance. Rubric numbers come from the scorer; the LLM only generates utterances.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from praxis.config import settings
from praxis.orchestrator.llm import LLMAdapter
from praxis.reports.synthesize import ReportSynthesizer
from praxis.retrieval.hybrid import HybridRetriever
from praxis.rounds.hr import HR_ROUND, RoundConfig
from praxis.schemas.report import band_for_score
from praxis.schemas.state import CompetencyState, GraphState, TurnRecord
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
    """Coverage-aware: the highest-weight competency not yet asked this round."""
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
    scored = [(c.weight, c.score) for c in competencies if c.score is not None]
    total = sum(w for w, _ in scored)
    if not scored or total <= 0:
        return None
    return sum(w * s for w, s in scored) / total


class InterviewNodes:
    def __init__(
        self,
        *,
        llm: LLMAdapter,
        scorer: ScorerAdapter,
        retriever: HybridRetriever,
        synthesizer: ReportSynthesizer,
        round_config: RoundConfig = HR_ROUND,
    ) -> None:
        self._llm = llm
        self._scorer = scorer
        self._retriever = retriever
        self._synthesizer = synthesizer
        self._round = round_config

    # --- intent classification ----------------------------------------------------------

    async def intent(self, state: GraphState) -> dict[str, Any]:
        out = await self._llm.complete_json(
            prompt=(
                f"Current question: {state.current_question or '(none yet)'}\n"
                f"Candidate said: {state.incoming_transcript or ''}\nReturn JSON."
            ),
            schema=_IntentOut,
            system=self._round.intent_system,
        )
        return {"last_intent": _normalize_intent(out.intent)}

    # --- light path (two-way interaction; not scored, NFR-5) ----------------------------

    async def clarify(self, state: GraphState) -> dict[str, Any]:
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
                system=self._round.clarify_system,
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
        answer = state.incoming_transcript or ""
        comp = state.current_competency
        grounding_docs = await self._retriever.search(
            collection=self._round.grounding_collection,
            query=comp or answer,
            top_n=settings.retrieval_n_rerank,
        )
        grounding = [d.text for d in grounding_docs]
        refs = [d.id for d in grounding_docs]

        rubric = resolve_rubric(self._round.rubric, state.rubric_weights)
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

    # --- planning (coverage-aware question selection) -----------------------------------

    async def plan(self, state: GraphState) -> dict[str, Any]:
        comp = _select_competency(state)
        query = comp.name if comp else "your background and experience"
        docs = await self._retriever.search(
            collection=self._round.question_collection,
            query=query,
            where=self._round.question_where(state.archetype),
            exclude_ids=set(state.asked_question_ids),
            top_n=settings.retrieval_n_rerank,
        )
        chosen = docs[0] if docs else None
        base_q = chosen.text if chosen else f"Tell me about a time that shows your {query}."

        system = self._round.question_system.format(persona=state.persona or {})
        lead = "Open the round warmly, then ask" if state.is_start else "Ask"
        out = await self._llm.complete_json(
            prompt=f"{lead}: {base_q}\nReturn JSON.", schema=_QuestionOut, system=system
        )
        utterance = out.question.strip() or base_q

        turn = TurnRecord(
            seq=len(state.turns),
            speaker="interviewer",
            text=utterance,
            competency=comp.name if comp else None,
            question=utterance,
            refs=[chosen.id] if chosen else [],
        )
        competencies = [
            c.model_copy(update={"asked_count": c.asked_count + 1})
            if comp and c.name == comp.name
            else c
            for c in state.competencies
        ]
        asked_ids = (
            [*state.asked_question_ids, chosen.id] if chosen else list(state.asked_question_ids)
        )
        return {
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
            "incoming_transcript": None,
        }

    # --- probing (targeted follow-up) ---------------------------------------------------

    async def probe(self, state: GraphState) -> dict[str, Any]:
        critique = (state.last_score or {}).get("critique", "")
        last_answer = next((t.text for t in reversed(state.turns) if t.speaker == "candidate"), "")
        system = self._round.probe_system.format(persona=state.persona or {})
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

    # --- report (synthesis from state only) ---------------------------------------------

    async def report(self, state: GraphState) -> dict[str, Any]:
        round_score = _aggregate_round(state.competencies)
        band = band_for_score(round_score)
        report = await self._synthesizer.synthesize(state, round_score=round_score, band=band)
        turn = TurnRecord(seq=len(state.turns), speaker="interviewer", text=report.closing)
        return {
            "turns": [*state.turns, turn],
            "round_complete": True,
            "round_score": round_score,
            "report": report.model_dump(),
            "pending_utterance": report.closing,
            "pending_kind": "closing",
            "should_score": False,
            "last_score": None,
            "incoming_transcript": None,
        }


# --- conditional edges (gates) ----------------------------------------------------------


def entry_router(state: GraphState) -> str:
    return "plan" if state.is_start else "intent"


def intent_router(state: GraphState) -> str:
    intent = state.last_intent
    if intent in ("clarification", "repeat", "hint"):
        return "clarify"
    if intent == "done":
        return "report"
    return "evaluate"


def route_after_eval(state: GraphState) -> str:
    overall = float((state.last_score or {}).get("overall", 0.0))
    if state.questions_asked >= settings.max_questions_per_round:
        return "report"
    if overall < settings.round_advance_threshold and state.probe_depth < settings.probe_depth_max:
        return "probe"
    if _has_next_competency(state):
        return "plan"
    return "report"
