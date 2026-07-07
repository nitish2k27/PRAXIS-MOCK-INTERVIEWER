"""End-to-end tests for the multi-round interview controller graph, driven entirely by fakes."""

from __future__ import annotations

from typing import TypeVar

import pytest
from pydantic import BaseModel

from praxis.orchestrator.graph import InterviewEngine, build_interview_graph
from praxis.orchestrator.llm import FakeLLM
from praxis.orchestrator.nodes import route_after_round
from praxis.reports.synthesize import FakeReportSynthesizer
from praxis.retrieval.chroma_store import FakeChromaStore
from praxis.retrieval.embeddings import FakeEmbeddings
from praxis.retrieval.hybrid import HybridRetriever
from praxis.retrieval.ingest import ingest
from praxis.retrieval.rerank import FakeReranker
from praxis.schemas.state import CompetencyState, GraphState
from praxis.scoring.scorer import FakeScorer

_T = TypeVar("_T", bound=BaseModel)


class _AutoLLM:
    """Answers any node call with a schema-appropriate response, so a full multi-round funnel can
    be driven without scripting the exact (implementation-detail) number of LLM calls."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete_json(
        self, *, prompt: str, schema: type[_T], system: str | None = None
    ) -> _T:
        self.calls += 1
        fields = schema.model_fields
        if "intent" in fields:
            return schema.model_validate({"intent": "answer"})
        if "question" in fields:
            return schema.model_validate({"question": f"Q{self.calls}"})
        if "reply" in fields:
            return schema.model_validate({"reply": "reply"})
        return schema()


async def _retriever() -> HybridRetriever:
    store = FakeChromaStore()
    embeddings = FakeEmbeddings()
    await ingest(store, embeddings)  # seed the real corpora into the fake store
    return HybridRetriever(store=store, embeddings=embeddings, reranker=FakeReranker())


async def _engine(llm: FakeLLM, scorer: FakeScorer) -> InterviewEngine:
    graph = build_interview_graph(
        llm=llm,
        scorer=scorer,
        retriever=await _retriever(),
        synthesizer=FakeReportSynthesizer(),
    )
    return InterviewEngine(graph)


def _initial(session_id: str) -> GraphState:
    # round_weights pins the plan to a single HR round (round_order ∩ enabled ∩ profile rounds);
    # screening_competencies is the HR competency source the controller seeds the round from.
    return GraphState(
        session_id=session_id,
        archetype="faang-structured",
        persona={"tone": "structured and rigorous"},
        round_weights={"hr": 1.0},
        screening_competencies=[
            CompetencyState(name="leadership", weight=0.6),
            CompetencyState(name="teamwork", weight=0.4),
        ],
    )


async def test_start_produces_opening_question() -> None:
    llm = FakeLLM([{"question": "To start, tell me about a time you led a team."}])
    engine = await _engine(llm, FakeScorer(default=0.8))

    state = await engine.start(_initial("s1"))

    assert state.pending_kind == "question"
    assert state.pending_utterance == "To start, tell me about a time you led a team."
    assert state.current_question == state.pending_utterance
    assert state.questions_asked == 1
    assert state.is_start is False
    # The highest-weight competency (leadership) is asked first.
    assert state.current_competency == "leadership"
    assert [t.speaker for t in state.turns] == ["interviewer"]


async def test_strong_answer_advances_to_next_competency() -> None:
    llm = FakeLLM(
        [
            {"question": "Tell me about leading a team."},  # opening
            {"intent": "answer"},  # classify
            {"question": "Now, tell me about teamwork."},  # next-competency plan
        ]
    )
    engine = await _engine(llm, FakeScorer(default=0.9))  # strong → advance

    await engine.start(_initial("s2"))
    state = await engine.process_turn("s2", "I led a launch and shipped on time with metrics.")

    assert state.should_score is True
    assert state.last_score is not None
    assert state.last_score["overall"] == pytest.approx(0.9)
    assert state.pending_kind == "question"
    assert state.current_competency == "teamwork"  # moved on
    # leadership scored from the answer.
    leadership = next(c for c in state.competencies if c.name == "leadership")
    assert leadership.score == pytest.approx(0.9)


async def test_weak_answer_triggers_probe() -> None:
    llm = FakeLLM(
        [
            {"question": "Tell me about leading a team."},
            {"intent": "answer"},
            {"question": "What was the measurable outcome?"},  # probe
        ]
    )
    engine = await _engine(llm, FakeScorer(default=0.2))  # weak → probe

    await engine.start(_initial("s3"))
    state = await engine.process_turn("s3", "We did some stuff, it went okay I guess.")

    assert state.pending_kind == "probe"
    assert state.probe_depth == 1
    assert state.current_competency == "leadership"  # still on the same competency


async def test_clarification_is_not_scored() -> None:
    llm = FakeLLM(
        [
            {"question": "Tell me about leading a team."},
            {"intent": "clarification"},
            {"reply": "Sure — think of any time you guided others toward a goal."},
        ]
    )
    scorer = FakeScorer(default=0.5)
    engine = await _engine(llm, scorer)

    await engine.start(_initial("s4"))
    state = await engine.process_turn("s4", "What do you mean by leadership?")

    assert state.pending_kind == "clarify"
    assert state.should_score is False
    assert scorer.calls == []  # the scorer was never invoked on a non-answer
    assert state.questions_asked == 1  # no new question consumed


async def test_done_intent_ends_round_with_report() -> None:
    llm = FakeLLM([{"question": "Tell me about leading a team."}, {"intent": "done"}])
    engine = await _engine(llm, FakeScorer(default=0.7))

    await engine.start(_initial("s5"))
    state = await engine.process_turn("s5", "I think I'm done here.")

    assert state.round_complete is True
    assert state.report is not None
    assert state.pending_kind == "closing"
    # No answer was scored before quitting, so the round is incomplete.
    assert state.report["overall_band"] == "incomplete"
    assert state.round_score is None


async def test_full_round_covers_all_competencies_then_reports() -> None:
    llm = FakeLLM(
        [
            {"question": "Tell me about leading a team."},  # opening (leadership)
            {"intent": "answer"},  # turn 1 classify
            {"question": "Now tell me about teamwork."},  # advance to teamwork
            {"intent": "answer"},  # turn 2 classify -> no next competency -> report
        ]
    )
    engine = await _engine(llm, FakeScorer(default=0.8))

    await engine.start(_initial("s6"))
    await engine.process_turn("s6", "I led a launch with measurable results.")
    state = await engine.process_turn("s6", "I pair well and unblock teammates often.")

    assert state.round_complete is True
    assert state.round_score == pytest.approx(0.8)  # weighted mean of both 0.8 scores
    assert state.report["overall_band"] == "strong"
    assert all(c.score is not None for c in state.competencies)
    # Every competency was asked exactly once.
    assert all(c.asked_count == 1 for c in state.competencies)


# --- multi-round controller (Phase 4) ---------------------------------------------------


def _multi_initial(session_id: str) -> GraphState:
    """A profile that calls for both enabled rounds (round plan → [system_design, hr])."""
    return GraphState(
        session_id=session_id,
        archetype="faang-structured",
        persona={"tone": "structured and rigorous"},
        round_weights={"system_design": 0.6, "hr": 0.4},
        screening_competencies=[CompetencyState(name="leadership", weight=1.0)],
    )


async def _drive_to_completion(engine: InterviewEngine, session_id: str) -> tuple[GraphState, int]:
    """Answer every question until the session completes; returns (final state, transitions)."""
    transitions = 0
    state: GraphState | None = None
    for i in range(40):
        state = await engine.process_turn(session_id, f"answer number {i}")
        if state.pending_round_transition is not None:
            transitions += 1
        if state.session_complete:
            break
    assert state is not None and state.session_complete, "session did not complete"
    return state, transitions


async def test_controller_sequences_system_design_then_hr_into_one_report() -> None:
    engine = await _engine(_AutoLLM(), FakeScorer(default=0.8))  # every round clears the gate

    opening = await engine.start(_multi_initial("m1"))
    assert opening.round_plan == ["system_design", "hr"]
    assert opening.round_type == "system_design"
    assert opening.current_round_index == 0
    assert opening.scenario is not None  # a design scenario was retrieved and posed
    assert opening.current_competency == "requirements"  # first design dimension

    state, transitions = await _drive_to_completion(engine, "m1")

    # Exactly one round transition fired (system_design → hr).
    assert transitions == 1
    # Both rounds ran and were snapshotted, in order.
    assert [r.round_type for r in state.round_results] == ["system_design", "hr"]
    design = state.round_results[0]
    assert {c.name for c in design.competencies} == {
        "requirements",
        "components",
        "tradeoffs",
        "scalability",
        "data_modeling",
    }
    # One cross-round report spanning both rounds.
    assert state.session_complete is True
    assert state.report["overall_band"] == "strong"
    assert [r["round_type"] for r in state.report["rounds"]] == ["system_design", "hr"]


async def test_controller_early_exits_when_first_round_misses_the_gate() -> None:
    engine = await _engine(_AutoLLM(), FakeScorer(default=0.2))  # below round_gate_threshold

    await engine.start(_multi_initial("m2"))
    state, transitions = await _drive_to_completion(engine, "m2")

    # No transition: the weak system-design round early-exits straight to the final report.
    assert transitions == 0
    assert [r.round_type for r in state.round_results] == ["system_design"]  # HR never ran
    assert state.current_round_index == 0
    assert len(state.report["rounds"]) == 1
    assert state.report["rounds"][0]["round_type"] == "system_design"


def test_route_after_round_gates_and_early_exits() -> None:
    base = GraphState(session_id="x", round_plan=["system_design", "hr"], current_round_index=0)
    # Passed the gate with a next round → advance.
    assert route_after_round(base.model_copy(update={"round_score": 0.8})) == "advance_round"
    # Below the gate → early exit.
    assert route_after_round(base.model_copy(update={"round_score": 0.2})) == "final_report"
    # No score (round produced nothing) → early exit.
    assert route_after_round(base.model_copy(update={"round_score": None})) == "final_report"
    # Passed the gate but it was the last round → finish.
    last = base.model_copy(update={"current_round_index": 1, "round_score": 0.9})
    assert route_after_round(last) == "final_report"
